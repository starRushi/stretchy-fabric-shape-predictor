// contact.h
// Self-contact for the fabric/print sheet: keeps parts of the sheet that start far apart from passing
// through each other.
//
// The sheet is sampled with "particles": every vertex plus the centroid of every triangle (fabric layer and
// print layer). Each particle has a radius (half the local thickness, inflated to a fraction of the mesh size
// so triangles cannot slip between particles). Two particles that were far apart in the flat, as-printed
// state repel each other with a smooth barrier once they get closer than the sum of their radii:
//
//     b(d) = -kappa (d - d0)^2 ln(d / d0)     for d < d0, 0 otherwise
//
// which grows to infinity as d -> 0 (incremental potential contact, Li et al. 2020). A conservative step
// limit (maxStep) stops any Newton step from moving two particles through each other.
#pragma once

#include <Eigen/Core>
#include <Eigen/SparseCore>

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <unordered_map>
#include <vector>

struct Particle
{
  int v[3];
  double w[3];
  int n;
  double r;
};

struct Contact
{
  std::vector<Particle> P;
  std::vector<Eigen::Vector3d> P0; // positions in the flat printed state
  double kappa = 0, exclude = 0, rmax = 0, rmin = 1e30;
  bool enabled = false;

  void build(const Eigen::MatrixX3d &V, const Eigen::MatrixX3i &F, const Eigen::MatrixX3i &PF,
             const Eigen::VectorXd &radius, double kappa_, double exclude_)
  {
    kappa = kappa_;
    exclude = exclude_;
    enabled = kappa > 0;
    P.clear();
    for(int i = 0; i < V.rows(); ++i) P.push_back(Particle{{i, 0, 0}, {1, 0, 0}, 1, radius(i)});
    auto addFaces = [&](const Eigen::MatrixX3i &G) {
      for(int f = 0; f < G.rows(); ++f)
      {
        Particle p{{G(f, 0), G(f, 1), G(f, 2)}, {1. / 3, 1. / 3, 1. / 3}, 3, 0};
        p.r = (radius(G(f, 0)) + radius(G(f, 1)) + radius(G(f, 2))) / 3;
        P.push_back(p);
      }
    };
    addFaces(F);
    addFaces(PF);
    P0.resize(P.size());
    Eigen::VectorXd X0(3 * V.rows());
    for(int i = 0; i < V.rows(); ++i) X0.segment<3>(3 * i) = V.row(i).transpose();
    for(size_t i = 0; i < P.size(); ++i)
    {
      P0[i] = pos(X0, i);
      rmax = std::max(rmax, P[i].r);
      rmin = std::min(rmin, P[i].r);
    }
  }

  Eigen::Vector3d pos(const Eigen::VectorXd &X, size_t i) const
  {
    Eigen::Vector3d p = Eigen::Vector3d::Zero();
    for(int k = 0; k < P[i].n; ++k) p += P[i].w[k] * X.segment<3>(3 * P[i].v[k]);
    return p;
  }

  bool excluded(size_t i, size_t j) const { return (P0[i] - P0[j]).squaredNorm() < exclude * exclude; }

  // All particle pairs closer than `range` (plus their radii) that are not excluded.
  template <class Fn> void forPairs(const Eigen::VectorXd &X, double range, Fn &&fn) const
  {
    const double cell = std::max(range + 2 * rmax, 1e-6);
    struct Key
    {
      long long k;
      bool operator==(const Key &o) const { return k == o.k; }
    };
    auto key = [](long long a, long long b, long long c) { return (a * 73856093LL) ^ (b * 19349663LL) ^ (c * 83492791LL); };
    std::unordered_map<long long, std::vector<int>> grid;
    std::vector<Eigen::Vector3d> pos_(P.size());
    std::vector<std::array<long long, 3>> cid(P.size());
    for(size_t i = 0; i < P.size(); ++i)
    {
      pos_[i] = pos(X, i);
      for(int a = 0; a < 3; ++a) cid[i][a] = (long long)std::floor(pos_[i](a) / cell);
      grid[key(cid[i][0], cid[i][1], cid[i][2])].push_back(int(i));
    }
    for(size_t i = 0; i < P.size(); ++i)
      for(int a = -1; a <= 1; ++a)
        for(int b = -1; b <= 1; ++b)
          for(int c = -1; c <= 1; ++c)
          {
            auto it = grid.find(key(cid[i][0] + a, cid[i][1] + b, cid[i][2] + c));
            if(it == grid.end()) continue;
            for(int j : it->second)
            {
              if(j <= int(i)) continue;
              // hash collisions: confirm the cell really is a neighbor
              if(std::abs(cid[j][0] - cid[i][0]) > 1 || std::abs(cid[j][1] - cid[i][1]) > 1 ||
                 std::abs(cid[j][2] - cid[i][2]) > 1)
                continue;
              double d = (pos_[i] - pos_[j]).norm();
              if(d >= range + P[i].r + P[j].r) continue;
              if(excluded(i, j)) continue;
              fn(i, size_t(j), pos_[i], pos_[j], d);
            }
          }
  }

  static double b(double d, double d0, double k) { return d >= d0 ? 0 : -k * (d - d0) * (d - d0) * std::log(d / d0); }
  static double db(double d, double d0, double k)
  {
    return d >= d0 ? 0 : -k * (2 * (d - d0) * std::log(d / d0) + (d - d0) * (d - d0) / d);
  }
  static double ddb(double d, double d0, double k)
  {
    return d >= d0 ? 0
                   : -k * (2 * std::log(d / d0) + 4 * (d - d0) / d - (d - d0) * (d - d0) / (d * d));
  }

  double energy(const Eigen::VectorXd &X) const
  {
    if(!enabled) return 0;
    double e = 0;
    bool bad = false;
    forPairs(X, 0, [&](size_t i, size_t j, const Eigen::Vector3d &, const Eigen::Vector3d &, double d) {
      if(d <= 1e-12) { bad = true; return; }
      e += b(d, P[i].r + P[j].r, kappa);
    });
    return bad ? std::numeric_limits<double>::infinity() : e;
  }

  void gradient(const Eigen::VectorXd &X, Eigen::VectorXd &G) const
  {
    if(!enabled) return;
    forPairs(X, 0, [&](size_t i, size_t j, const Eigen::Vector3d &pi, const Eigen::Vector3d &pj, double d) {
      Eigen::Vector3d g = db(d, P[i].r + P[j].r, kappa) * (pi - pj) / d;
      for(int k = 0; k < P[i].n; ++k) G.segment<3>(3 * P[i].v[k]) += P[i].w[k] * g;
      for(int k = 0; k < P[j].n; ++k) G.segment<3>(3 * P[j].v[k]) -= P[j].w[k] * g;
    });
  }

  // Positive semi-definite approximation of the Hessian (the negative tangential part is dropped).
  void triplets(const Eigen::VectorXd &X, std::vector<Eigen::Triplet<double>> &T, int *nContacts = nullptr) const
  {
    if(!enabled) return;
    int count = 0;
    forPairs(X, 0, [&](size_t i, size_t j, const Eigen::Vector3d &pi, const Eigen::Vector3d &pj, double d) {
      double d0 = P[i].r + P[j].r;
      Eigen::Vector3d u = (pi - pj) / d;
      Eigen::Matrix3d K = ddb(d, d0, kappa) * u * u.transpose() +
                          std::max(db(d, d0, kappa) / d, 0.0) * (Eigen::Matrix3d::Identity() - u * u.transpose());
      ++count;
      int vs[6];
      double ws[6];
      int m = 0;
      for(int k = 0; k < P[i].n; ++k) { vs[m] = P[i].v[k]; ws[m++] = P[i].w[k]; }
      for(int k = 0; k < P[j].n; ++k) { vs[m] = P[j].v[k]; ws[m++] = -P[j].w[k]; }
      for(int a = 0; a < m; ++a)
        for(int c = 0; c < m; ++c)
        {
          if(vs[a] > vs[c]) continue; // upper triangle only
          Eigen::Matrix3d B = ws[a] * ws[c] * K;
          for(int r = 0; r < 3; ++r)
            for(int s = 0; s < 3; ++s) T.emplace_back(3 * vs[a] + r, 3 * vs[c] + s, B(r, s));
        }
    });
    if(nContacts) *nContacts = count;
  }

  // Smallest distance between contacting particles as a fraction of their contact distance (1 = no contact).
  double closest(const Eigen::VectorXd &X) const
  {
    double m = 1;
    if(enabled)
      forPairs(X, 0, [&](size_t i, size_t j, const Eigen::Vector3d &, const Eigen::Vector3d &, double d) {
        m = std::min(m, d / (P[i].r + P[j].r));
      });
    return m;
  }

  int count(const Eigen::VectorXd &X) const
  {
    int n = 0;
    if(enabled) forPairs(X, 0, [&](size_t, size_t, const Eigen::Vector3d &, const Eigen::Vector3d &, double) { ++n; });
    return n;
  }

  // Largest fraction t in (0, 1] of the step dX that keeps every non-excluded particle pair at least
  // 20% of its current distance apart (a conservative continuous-collision bound).
  double maxStep(const Eigen::VectorXd &X, const Eigen::VectorXd &dX) const
  {
    if(!enabled) return 1;
    double M = 0;
    for(size_t i = 0; i < P.size(); ++i) M = std::max(M, (pos(dX, i)).norm());
    if(M < 1e-14) return 1;
    double t = 1;
    forPairs(X, 2 * M, [&](size_t i, size_t j, const Eigen::Vector3d &pi, const Eigen::Vector3d &pj, double d) {
      double rel = (pos(dX, i) - pos(dX, j)).norm();
      if(rel > 1e-14) t = std::min(t, 0.8 * d / rel);
    });
    return t;
  }
};
