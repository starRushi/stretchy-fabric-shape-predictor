// release_sim.cpp
// Predicts the shape of a print-on-prestretched-fabric part after the fabric is released.
//
// Model (all units: mm, MPa = N/mm^2, energies in N*mm):
//   * Fabric: neo-Hookean membrane over every triangle. Its rest shape is the printed (stretched)
//     geometry divided by (1 + stretch) in x and y, so releasing the frame lets it contract.
//   * Fabric bending: discrete-shell hinges with the fabric thickness.
//   * Print: one membrane + one bending model per print material, only on printed triangles,
//     with the printed geometry as rest shape (the print is deposited unstrained) and the
//     per-triangle print height as thickness. Print and fabric share vertices, i.e. the bond
//     is assumed perfect.
//   * The release is applied gradually (continuation) and each step is solved with a
//     regularized Newton method with backtracking line search.
//
// Built on fabsim (c) David Jourdan, MPL-2.0, https://github.com/DavidJourdan/fabsim

#include <fsim/ElasticMembrane.h>
#include <fsim/ElasticShell.h>
#include <fsim/NeoHookeanElement.h>
#include <fsim/StVKElement.h>

#include "contact.h"
#include "table.h"

#include <Eigen/Core>
#include <Eigen/SparseCholesky>
#include <Eigen/Geometry>
#include <Eigen/Eigenvalues>

#include <chrono>
#include <cstdlib>
#include <cmath>
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#include <string>
#include <vector>
#include <array>

using namespace Eigen;
using fsim::Mat3;

struct Material
{
  std::string name, law; // law: "neohookean" or "stvk"
  double E = 1, nu = 0.3;
};

struct Scene
{
  double sx = 0.5, sy = 0.5;                       // pre-stretch (0.5 = stretched to 150%)
  double fabE = 1.0, fabNu = 0.3, fabT = 0.5;      // fabric
  double fabBendE = -1;                            // stiffness used for fabric bending (knits bend far more
                                                   // easily than a solid sheet of the same stretch stiffness)
  std::vector<Material> mats;
  MatrixX3d V;     // printed (stretched, flat) geometry
  MatrixX3i F;
  VectorXi faceMat;    // unused for fabric faces (kept for compatibility)
  VectorXd faceH;
  MatrixX3i PF;        // print faces (indices into the top layer vertices)
  VectorXi pfMat;      // print material per print face
  VectorXd pfH;        // print height per print face
  std::vector<std::array<double, 4>> springs; // i, j, rest length, stiffness (bond between layers)
  std::vector<std::array<double, 5>> directors; // ti, tj, bi, bj, stiffness
  VectorXd X0;         // optional initial guess (perturbed)
  double contactKappa = 0, contactExclude = 0;
  bool table = false;
  double tableKappa = 0;
  int gravitySteps = 4;
  std::vector<int> push;        // center vertices nudged toward the print side while the fabric relaxes
  double pushForce = 0;         // total force of that nudge (N); removed before the final shape is solved
  std::vector<int> hoop;        // fabric vertices clamped in a hoop (edge of the fabric disk)
  double hoopTension = 0;       // extra stretch of the fabric in the hoop (0 = mounted relaxed)
  double tableZ = std::nan(""); // table height override (hoop mode: the hoop's depth below the fabric)
  VectorXd weight;     // per-vertex weight (N) for the table phase
  VectorXd tableRadius; // per-vertex half thickness used against the table (real thickness, not inflated)
  VectorXd radius;     // per-vertex contact radius
  int steps = 8;
  int maxNewton = 200;
  double tol = 1e-7;   // relative gradient tolerance
  double kick = 0.02;  // size (mm) of the random nudge used to leave an unstable balance
  double forceTol = 0; // absolute tolerance on the largest leftover force at any vertex (N)
};

static Scene readScene(const std::string &path)
{
  Scene s;
  std::ifstream in(path);
  if(!in) { std::cerr << "cannot open " << path << "\n"; std::exit(1); }
  std::string key;
  int nV = 0, nF = 0;
  while(in >> key)
  {
    if(key == "prestretch") in >> s.sx >> s.sy;
    else if(key == "fabric") in >> s.fabE >> s.fabNu >> s.fabT;
    else if(key == "fabricbend") in >> s.fabBendE;
    else if(key == "material") { Material m; in >> m.name >> m.law >> m.E >> m.nu; s.mats.push_back(m); }
    else if(key == "steps") in >> s.steps;
    else if(key == "maxnewton") in >> s.maxNewton;
    else if(key == "tol") in >> s.tol;
    else if(key == "forcetol") in >> s.forceTol;
    else if(key == "kick") in >> s.kick;
    else if(key == "vertices")
    {
      in >> nV; s.V.resize(nV, 3); s.X0.resize(3 * nV);
      for(int i = 0; i < nV; ++i)
      {
        double x, y, z, z0; in >> x >> y >> z >> z0;
        s.V.row(i) << x, y, z;
        s.X0.segment<3>(3 * i) << x, y, z0;
      }
    }
    else if(key == "faces")
    {
      in >> nF; s.F.resize(nF, 3); s.faceMat.resize(nF); s.faceH.resize(nF);
      for(int i = 0; i < nF; ++i) in >> s.F(i, 0) >> s.F(i, 1) >> s.F(i, 2) >> s.faceMat(i) >> s.faceH(i);
    }
    else if(key == "printfaces")
    {
      int n; in >> n; s.PF.resize(n, 3); s.pfMat.resize(n); s.pfH.resize(n);
      for(int i = 0; i < n; ++i) in >> s.PF(i, 0) >> s.PF(i, 1) >> s.PF(i, 2) >> s.pfMat(i) >> s.pfH(i);
    }
    else if(key == "springs")
    {
      int n; in >> n; s.springs.resize(n);
      for(int i = 0; i < n; ++i) in >> s.springs[i][0] >> s.springs[i][1] >> s.springs[i][2] >> s.springs[i][3];
    }
    else if(key == "contact") in >> s.contactKappa >> s.contactExclude;
    else if(key == "table") { int on; in >> on >> s.tableKappa >> s.gravitySteps; s.table = on != 0; }
    else if(key == "hoop")
    {
      int n; in >> s.hoopTension >> n; s.hoop.resize(n);
      for(int i = 0; i < n; ++i) in >> s.hoop[i];
    }
    else if(key == "tablez") in >> s.tableZ;
    else if(key == "push")
    {
      int n; in >> s.pushForce >> n; s.push.resize(n);
      for(int i = 0; i < n; ++i) in >> s.push[i];
    }
    else if(key == "tableradius")
    {
      int n; in >> n; s.tableRadius.resize(n);
      for(int i = 0; i < n; ++i) in >> s.tableRadius(i);
    }
    else if(key == "weight")
    {
      int n; in >> n; s.weight.resize(n);
      for(int i = 0; i < n; ++i) in >> s.weight(i);
    }
    else if(key == "radius")
    {
      int n; in >> n; s.radius.resize(n);
      for(int i = 0; i < n; ++i) in >> s.radius(i);
    }
    else if(key == "directors")
    {
      int n; in >> n; s.directors.resize(n);
      for(int i = 0; i < n; ++i) for(int c = 0; c < 5; ++c) in >> s.directors[i][c];
    }
    else { std::string rest; std::getline(in, rest); } // comment / unknown
  }
  return s;
}

// Sum of energies with type erasure so we can rebuild per continuation step.
struct Energy
{
  virtual ~Energy() = default;
  virtual double energy(const VectorXd &X) const = 0;
  virtual void gradient(const VectorXd &X, VectorXd &G) const = 0;
  virtual void triplets(const VectorXd &X, std::vector<Triplet<double>> &T) const = 0;
};
template <class M> struct EnergyT : Energy
{
  M m;
  explicit EnergyT(M &&mm) : m(std::move(mm)) {}
  double energy(const VectorXd &X) const override { return m.energy(Ref<const VectorXd>(X)); }
  void gradient(const VectorXd &X, VectorXd &G) const override
  {
    Ref<VectorXd> GR(G);
    m.gradient(Ref<const VectorXd>(X), GR);
  }
  void triplets(const VectorXd &X, std::vector<Triplet<double>> &T) const override
  {
    auto t = m.hessianTriplets(Ref<const VectorXd>(X));
    T.insert(T.end(), t.begin(), t.end());
  }
};

// Stiff springs tying the print layer to the fabric layer (perfect bond).
struct Springs : Energy
{
  std::vector<std::array<double, 4>> sp;
  double energy(const VectorXd &X) const override
  {
    double e = 0;
    for(auto &q : sp)
    {
      int i = int(q[0]), j = int(q[1]);
      double l = (X.segment<3>(3 * i) - X.segment<3>(3 * j)).norm();
      e += 0.5 * q[3] * (l - q[2]) * (l - q[2]);
    }
    return e;
  }
  void gradient(const VectorXd &X, VectorXd &G) const override
  {
    for(auto &q : sp)
    {
      int i = int(q[0]), j = int(q[1]);
      Vector3d d = X.segment<3>(3 * i) - X.segment<3>(3 * j);
      double l = d.norm();
      Vector3d f = q[3] * (l - q[2]) * d / l;
      G.segment<3>(3 * i) += f;
      G.segment<3>(3 * j) -= f;
    }
  }
  void triplets(const VectorXd &X, std::vector<Triplet<double>> &T) const override
  {
    // full 3x3 blocks; the solver only reads the upper triangle
    for(auto &q : sp)
    {
      int i = int(q[0]), j = int(q[1]);
      Vector3d d = X.segment<3>(3 * i) - X.segment<3>(3 * j);
      double l = d.norm();
      Vector3d u = d / l;
      Matrix3d H = q[3] * (u * u.transpose() + (1 - q[2] / l) * (Matrix3d::Identity() - u * u.transpose()));
      int a = std::min(i, j), b = std::max(i, j);
      for(int r = 0; r < 3; ++r)
        for(int c = 0; c < 3; ++c)
        {
          T.emplace_back(3 * i + r, 3 * i + c, H(r, c));
          T.emplace_back(3 * j + r, 3 * j + c, H(r, c));
          T.emplace_back(3 * a + r, 3 * b + c, -H(r, c));
        }
    }
  }
};

// No-sliding bond between the layers, per fabric edge (i, j) and the print edge above it:
// the average of the two vertical segments must stay perpendicular to the edge.
// This stops the layers sliding (shear) but adds no bending stiffness, so the layers
// can stretch differently as in a thin bonded bilayer.
// Energy per entry: k/2 * s^2 with s = (x_ti - x_bi + x_tj - x_bj) . (x_bj - x_bi)
struct Directors : Energy
{
  std::vector<std::array<double, 5>> dr; // ti, tj, bi, bj, k
  double energy(const VectorXd &X) const override
  {
    double e = 0;
    for(auto &q : dr)
    {
      int ti = int(q[0]), tj = int(q[1]), bi = int(q[2]), bj = int(q[3]);
      Vector3d D = X.segment<3>(3 * ti) - X.segment<3>(3 * bi) + X.segment<3>(3 * tj) - X.segment<3>(3 * bj);
      double sv = D.dot(X.segment<3>(3 * bj) - X.segment<3>(3 * bi));
      e += 0.5 * q[4] * sv * sv;
    }
    return e;
  }
  void gradient(const VectorXd &X, VectorXd &G) const override
  {
    for(auto &q : dr)
    {
      int ti = int(q[0]), tj = int(q[1]), bi = int(q[2]), bj = int(q[3]);
      Vector3d D = X.segment<3>(3 * ti) - X.segment<3>(3 * bi) + X.segment<3>(3 * tj) - X.segment<3>(3 * bj);
      Vector3d e = X.segment<3>(3 * bj) - X.segment<3>(3 * bi);
      double c = q[4] * D.dot(e);
      G.segment<3>(3 * ti) += c * e;
      G.segment<3>(3 * tj) += c * e;
      G.segment<3>(3 * bi) += c * (-e - D);
      G.segment<3>(3 * bj) += c * (-e + D);
    }
  }
  void triplets(const VectorXd &X, std::vector<Triplet<double>> &T) const override
  {
    static const double S[4][4] = {{0, 0, -1, 1}, {0, 0, -1, 1}, {-1, -1, 2, 0}, {1, 1, 0, -2}};
    for(auto &q : dr)
    {
      int id[4] = {int(q[0]), int(q[1]), int(q[2]), int(q[3])};
      Vector3d D = X.segment<3>(3 * id[0]) - X.segment<3>(3 * id[2]) + X.segment<3>(3 * id[1]) - X.segment<3>(3 * id[3]);
      Vector3d e = X.segment<3>(3 * id[3]) - X.segment<3>(3 * id[2]);
      double k = q[4], sv = D.dot(e);
      Vector3d g[4] = {e, e, -e - D, -e + D};
      for(int a = 0; a < 4; ++a)
        for(int c = 0; c < 4; ++c)
        {
          if(id[a] > id[c]) continue; // upper triangle only
          Matrix3d H = k * g[a] * g[c].transpose() + k * sv * S[a][c] * Matrix3d::Identity();
          for(int r = 0; r < 3; ++r)
            for(int cc = 0; cc < 3; ++cc) T.emplace_back(3 * id[a] + r, 3 * id[c] + cc, H(r, cc));
        }
    }
  }
};

static Contact g_contact;
static TableGravity g_table;
struct TableEnergy : Energy
{
  double energy(const VectorXd &X) const override { return g_table.energy(X); }
  void gradient(const VectorXd &X, VectorXd &G) const override { g_table.gradient(X, G); }
  void triplets(const VectorXd &X, std::vector<Triplet<double>> &T) const override { g_table.triplets(X, T); }
};
struct ContactEnergy : Energy
{
  double energy(const VectorXd &X) const override { return g_contact.energy(X); }
  void gradient(const VectorXd &X, VectorXd &G) const override { g_contact.gradient(X, G); }
  void triplets(const VectorXd &X, std::vector<Triplet<double>> &T) const override { g_contact.triplets(X, T); }
};

// A gentle push on the center toward the print side (like popping the center up with a finger). It only
// selects which way the center buckles; it is switched off before the final shape is solved.
struct Push : Energy
{
  std::vector<int> v;
  double f = 0; // force per vertex
  double energy(const VectorXd &X) const override { double e = 0; for(int i : v) e -= f * X(3 * i + 2); return e; }
  void gradient(const VectorXd &X, VectorXd &G) const override { for(int i : v) G(3 * i + 2) -= f; }
  void triplets(const VectorXd &, std::vector<Triplet<double>> &) const override {}
};
static bool g_pushOn = false;

// Degrees of freedom held in place (vertices clamped in the hoop). Their gradient entries are zeroed and
// their Hessian rows/columns replaced by the identity, so Newton never moves them.
static std::vector<char> g_fixed;

struct Model
{
  std::vector<std::unique_ptr<Energy>> parts;
  int ndof = 0;
  double energy(const VectorXd &X) const { double e = 0; for(auto &p : parts) e += p->energy(X); return e; }
  VectorXd gradient(const VectorXd &X) const
  {
    VectorXd g = VectorXd::Zero(ndof);
    for(auto &p : parts) p->gradient(X, g);
    if(!g_fixed.empty())
      for(int i = 0; i < ndof; ++i) if(g_fixed[i]) g(i) = 0;
    return g;
  }
  SparseMatrix<double> hessian(const VectorXd &X) const
  {
    std::vector<Triplet<double>> T;
    for(auto &p : parts) p->triplets(X, T);
    if(!g_fixed.empty())
    {
      std::vector<Triplet<double>> T2;
      T2.reserve(T.size());
      for(auto &t : T) if(!g_fixed[t.row()] && !g_fixed[t.col()]) T2.push_back(t);
      for(int i = 0; i < ndof; ++i) if(g_fixed[i]) T2.emplace_back(i, i, 1.0);
      T.swap(T2);
    }
    SparseMatrix<double> H(ndof, ndof);
    H.setFromTriplets(T.begin(), T.end());
    return H;
  }
};

// Discrete-shell hinges overestimate plate bending energy by a mesh-dependent constant (~3.5 for
// isotropic Delaunay meshes). Measure it on this mesh: bend the flat fabric mesh into gentle cylinders
// about x and y and compare with plate theory D/2 kappa^2 A.
static double bendingCalibration(const Scene &s)
{
  double E = 1, nu = 0.3, h = 1, R = 1e3;
  fsim::DiscreteShell<> shell(s.V, s.F, h, E, nu);
  double A = 0;
  for(int i = 0; i < s.F.rows(); ++i)
    A += (s.V.row(s.F(i, 1)) - s.V.row(s.F(i, 0))).cross(s.V.row(s.F(i, 2)) - s.V.row(s.F(i, 0))).norm() / 2;
  double D = E * h * h * h / (12 * (1 - nu * nu)), ratio = 0;
  for(int axis = 0; axis < 2; ++axis)
  {
    VectorXd X(3 * s.V.rows());
    for(int i = 0; i < s.V.rows(); ++i)
    {
      double a = s.V(i, axis) / R, t = s.V(i, 1 - axis);
      Vector3d p = axis == 0 ? Vector3d(R * sin(a), t, R * (1 - cos(a))) : Vector3d(t, R * sin(a), R * (1 - cos(a)));
      X.segment<3>(3 * i) = p;
    }
    ratio += shell.energy(Ref<const VectorXd>(X)) / (D / 2 / R / R * A) / 2;
  }
  return ratio;
}
static double g_bendCal = 1;

static Model buildModel(const Scene &s, double release /*0..1*/)
{
  Model M;
  M.ndof = 3 * s.V.rows();
  // fabric rest shape: shrink the printed geometry by (1 + stretch * release)
  MatrixX3d Vrest = s.V;
  Vrest.col(0) /= (1 + s.sx * release);
  Vrest.col(1) /= (1 + s.sy * release);
  M.parts.emplace_back(new EnergyT<fsim::NeoHookeanMembrane>(
      fsim::NeoHookeanMembrane(Vrest, s.F, s.fabT, s.fabE, s.fabNu)));
  M.parts.emplace_back(new EnergyT<fsim::DiscreteShell<>>(
      fsim::DiscreteShell<>(Vrest, s.F, s.fabT, (s.fabBendE > 0 ? s.fabBendE : s.fabE) / g_bendCal, s.fabNu)));

  for(int k = 0; k < (int)s.mats.size(); ++k)
  {
    std::vector<int> idx;
    for(int i = 0; i < s.PF.rows(); ++i) if(s.pfMat(i) == k) idx.push_back(i);
    if(idx.empty()) continue;
    MatrixX3i Fk(idx.size(), 3);
    std::vector<double> hk(idx.size());
    for(size_t j = 0; j < idx.size(); ++j) { Fk.row(j) = s.PF.row(idx[j]); hk[j] = s.pfH(idx[j]); }
    const Material &m = s.mats[k];
    if(m.law == "stvk")
      M.parts.emplace_back(new EnergyT<fsim::StVKMembrane>(fsim::StVKMembrane(s.V, Fk, hk, m.E, m.nu)));
    else
      M.parts.emplace_back(new EnergyT<fsim::NeoHookeanMembrane>(fsim::NeoHookeanMembrane(s.V, Fk, hk, m.E, m.nu)));
    M.parts.emplace_back(new EnergyT<fsim::DiscreteShell<>>(fsim::DiscreteShell<>(s.V, Fk, hk, m.E / g_bendCal, m.nu)));
  }
  if(!s.springs.empty()) { auto sp = new Springs; sp->sp = s.springs; M.parts.emplace_back(sp); }
  if(!s.directors.empty()) { auto dd = new Directors; dd->dr = s.directors; M.parts.emplace_back(dd); }
  if(g_contact.enabled) M.parts.emplace_back(new ContactEnergy);
  if(g_table.enabled) M.parts.emplace_back(new TableEnergy);
  if(g_pushOn && !s.push.empty())
  {
    auto pp = new Push; pp->v = s.push; pp->f = s.pushForce / s.push.size();
    M.parts.emplace_back(pp);
  }
  return M;
}

static double g_lastMaxForce = 0;
// Regularized Newton with backtracking line search.
static bool solve(const Model &M, VectorXd &X, const Scene &s, int &iters, double &gnorm)
{
  double lambda = 1e-6;
  VectorXd g = M.gradient(X);
  double g0 = std::max(g.norm(), 1e-12), e = M.energy(X);
  SimplicialLDLT<SparseMatrix<double>, Upper> solver;  // fabsim returns the upper triangle only
  bool patternDone = false;
  int stalled = 0, kicks = 0;
  auto maxForce = [](const VectorXd &gg) {
    double m = 0;
    for(int i = 0; i < gg.size() / 3; ++i) m = std::max(m, gg.segment<3>(3 * i).norm());
    return m;
  };
  for(iters = 0; iters < s.maxNewton; ++iters)
  {
    gnorm = g.norm();
    if(gnorm < s.tol * g0 || gnorm < 1e-9 || maxForce(g) < s.forceTol)
    {
      // Balanced, but is it stable? A flat sheet under compression is balanced yet would buckle at the
      // slightest touch. If the stiffness matrix is not positive definite, give the sheet a tiny random
      // out-of-plane kick and keep going, so it falls into a real (stable) shape.
      bool stable = true;
      if(kicks < 8)
      {
        SparseMatrix<double> Hs = M.hessian(X);
        double md = Hs.diagonal().cwiseAbs().mean();
        for(int i = 0; i < Hs.rows(); ++i) Hs.coeffRef(i, i) += 1e-10 * md;
        SimplicialLDLT<SparseMatrix<double>, Upper> chk(Hs);
        stable = chk.info() == Success && (chk.vectorD().array() > 0).all();
      }
      if(stable) { g_lastMaxForce = maxForce(g); return true; }
      ++kicks;
      std::srand(1234 + kicks);
      // smooth random field (sum of random long waves): white noise would crease tiny triangles
      VectorXd dz = VectorXd::Zero(X.size() / 3);
      double span = std::max(s.V.col(0).maxCoeff() - s.V.col(0).minCoeff(), s.V.col(1).maxCoeff() - s.V.col(1).minCoeff());
      double wmin = std::min(400 * s.kick, span / 4), wmax = span / 2; // kick = 1% of the mesh size -> >= 4 triangles
      const int K = 32;
      for(int k = 0; k < K; ++k)
      {
        double u1 = std::rand() / double(RAND_MAX), u2 = std::rand() / double(RAND_MAX), u3 = std::rand() / double(RAND_MAX);
        double wl = wmin * std::pow(wmax / wmin, u1), th = 2 * M_PI * u2, ph = 2 * M_PI * u3;
        double kx = 2 * M_PI / wl * std::cos(th), ky = 2 * M_PI / wl * std::sin(th);
        for(int i = 0; i < dz.size(); ++i) dz(i) += std::cos(kx * s.V(i, 0) + ky * s.V(i, 1) + ph);
      }
      dz *= s.kick / std::sqrt(double(K) / 2);
      if(g_table.enabled) dz = dz.cwiseAbs();
      for(int i = 0; i < dz.size(); ++i)
        if(!g_fixed.empty() && g_fixed[3 * i + 2]) dz(i) = 0;
      for(auto &q : s.springs) dz(int(q[0])) = dz(int(q[1])); // resin moves with the fabric under it
      for(int i = 0; i < dz.size(); ++i) X(3 * i + 2) += dz(i);
      g = M.gradient(X); e = M.energy(X); gnorm = g.norm();
      lambda = 1e-4;
      if(std::getenv("SIM_DEBUG")) std::cerr << "    unstable balance: kick " << kicks << "\n";
    }
    if(stalled >= 15) break; // line search keeps failing: give up on this step, report it
    auto tp0 = std::chrono::steady_clock::now();
    SparseMatrix<double> H = M.hessian(X);
    auto tp1 = std::chrono::steady_clock::now();
    int nfac = 0;
    VectorXd diag = H.diagonal().cwiseAbs().array() + 1e-8 * H.diagonal().cwiseAbs().mean();
    // Uniform shift (H + mu I): stiff in-plane directions are barely affected while soft out-of-plane
    // buckling directions get just enough to be solvable. Much faster than a per-DOF shift when thin
    // fabric buckles.
    static const bool uniformReg = !std::getenv("SIM_REG_DIAG");
    if(uniformReg) diag.setConstant(H.diagonal().cwiseAbs().mean());
    VectorXd d;
    for(int tries = 0; tries < 30; ++tries)
    {
      SparseMatrix<double> A = H;
      for(int i = 0; i < A.rows(); ++i) A.coeffRef(i, i) += lambda * diag(i);
      if(tries == 0 || !patternDone) { solver.analyzePattern(A); patternDone = true; } // contacts change the pattern
      solver.factorize(A); ++nfac;
      bool ok = solver.info() == Success;
      if(ok)
      {
        d = solver.solve(-g);
        // require a descent direction and a positive-definite factorization
        ok = d.allFinite() && d.dot(g) < 0 && (solver.vectorD().array() > 0).all();
      }
      if(ok) break;
      lambda = std::max(lambda * 4, 1e-10);
      d.resize(0);
    }
    if(d.size() == 0)
    {
      std::cerr << "  could not find a descent direction (gradient finite: " << g.allFinite()
                << ", hessian finite: " << VectorXd(H.coeffs()).allFinite() << ")\n";
      return false;
    }
    auto tp2 = std::chrono::steady_clock::now();
    // contact: cap the largest move per iteration, then never let two particles pass through each other
    double t = 1;
    if(g_contact.enabled)
    {
      double M = 0;
      for(int i = 0; i < d.size() / 3; ++i) M = std::max(M, d.segment<3>(3 * i).norm());
      double cap = 4 * 2 * g_contact.rmax;
      if(M > cap) d *= cap / M;
      t = g_contact.maxStep(X, d);
    }
    if(g_table.enabled) t = std::min(t, g_table.maxStep(X, d));
    // backtracking (Armijo)
    double slope = g.dot(d);
    VectorXd Xn;
    double en;
    while(true)
    {
      Xn = X + t * d;
      en = M.energy(Xn);
      if(std::isfinite(en) && en <= e + 1e-4 * t * slope) break;
      t *= 0.5;
      if(t < 1e-10) break;
    }
    if(t < 1e-10) { lambda *= 100; ++stalled; continue; }
    bool fullStep = (t == 1);
    stalled = (t < 1e-4) ? stalled + 1 : 0;
    X = Xn; e = en; g = M.gradient(X);
    if(std::getenv("SIM_PROFILE"))
    {
      auto tp3 = std::chrono::steady_clock::now();
      auto ms = [](std::chrono::steady_clock::time_point a, std::chrono::steady_clock::time_point b) { return std::chrono::duration<double, std::milli>(b - a).count(); };
      std::cerr << "    prof hessian " << ms(tp0, tp1) << " ms, " << nfac << " factorizations " << ms(tp1, tp2) << " ms, line search+grad " << ms(tp2, tp3) << " ms\n";
    }
    if(std::getenv("SIM_DEBUG")) std::cerr << "    it " << iters << " E " << e << " |g| " << g.norm() << " t " << t << " lambda " << lambda << "\n";
    lambda = (fullStep && nfac == 1) ? std::max(lambda / 4, 1e-12) : lambda; // only relax when it worked first try
  }
  gnorm = g.norm();
  g_lastMaxForce = maxForce(g);
  return gnorm < 1e-4 * g0 || g_lastMaxForce < s.forceTol;
}

static void writeObj(const std::string &path, const VectorXd &X, const MatrixX3i &F)
{
  std::ofstream out(path);
  out.precision(8);
  for(int i = 0; i < X.size() / 3; ++i) out << "v " << X(3 * i) << " " << X(3 * i + 1) << " " << X(3 * i + 2) << "\n";
  for(int i = 0; i < F.rows(); ++i) out << "f " << F(i, 0) + 1 << " " << F(i, 1) + 1 << " " << F(i, 2) + 1 << "\n";
}

int main(int argc, char **argv)
{
  if(argc < 3) { std::cerr << "usage: release_sim scene.txt out_prefix\n"; return 1; }
  Scene s = readScene(argv[1]);
  std::string prefix = argv[2];
  std::cout << "vertices " << s.V.rows() << ", faces " << s.F.rows() << ", materials " << s.mats.size()
            << ", prestretch " << s.sx << " x " << s.sy << "\n";
  VectorXd X = s.X0;
  g_bendCal = bendingCalibration(s);
  if(s.contactKappa > 0)
  {
    if(s.radius.size() != s.V.rows()) { std::cerr << "contact needs a radius per vertex\n"; return 1; }
    g_contact.build(s.V, s.F, s.PF, s.radius, s.contactKappa, s.contactExclude);
    std::cout << "self-contact on: " << g_contact.P.size() << " particles\n";
  }
  std::cout << "bending calibration factor " << g_bendCal << "\n";
  if(std::getenv("SIM_FDCHECK"))
  {
    Model M = buildModel(s, 0.5);
    VectorXd Xp = X + 0.3 * VectorXd::Random(X.size());
    if(g_contact.enabled)
    {
      // fold the right half over the left half so contacts are active
      for(int i = 0; i < Xp.size() / 3; ++i)
        if(s.V(i, 0) > 0) { Xp(3 * i) = -s.V(i, 0) - 0.3; Xp(3 * i + 2) = s.V(i, 2) + 1.2 * g_contact.rmin + 0.05 * std::sin(7.0 * i); }
      std::cout << "contacts in test state: " << g_contact.count(Xp) << "\n";
    }
    VectorXd d = VectorXd::Random(X.size());
    for(size_t k = 0; k < M.parts.size(); ++k)
    {
      auto &p = M.parts[k];
      VectorXd g = VectorXd::Zero(X.size()); p->gradient(Xp, g);
      std::vector<Triplet<double>> T; p->triplets(Xp, T);
      SparseMatrix<double> H(X.size(), X.size()); H.setFromTriplets(T.begin(), T.end());
      double h = 1e-6;
      double fdE = (p->energy(Xp + h * d) - p->energy(Xp - h * d)) / (2 * h);
      VectorXd gp = VectorXd::Zero(X.size()), gm = VectorXd::Zero(X.size());
      p->gradient(Xp + h * d, gp); p->gradient(Xp - h * d, gm);
      VectorXd fdG = (gp - gm) / (2 * h);
      std::cout << "part " << k << ": grad.d " << g.dot(d) << " vs fd " << fdE << " | H*d err "
                << (H.selfadjointView<Upper>() * d - fdG).norm() / fdG.norm() << "\n";
    }
    return 0;
  }
  auto t0 = std::chrono::steady_clock::now();
  bool allOk = true;
  double worstForce = 0;
  Scene sRun = s;
  if(s.table)
  {
    // The fabric is released while lying on the print bed: table and gravity are on from the start.
    int n = X.size() / 3;
    VectorXd rad = s.tableRadius.size() == n ? s.tableRadius
                   : (s.radius.size() == n ? s.radius : VectorXd::Constant(n, s.fabT / 2));
    double zmin = 1e30;
    for(int i = 0; i < n; ++i) zmin = std::min(zmin, X(3 * i + 2) - 1.05 * rad(i));
    g_table.enabled = true;
    g_table.zt = std::isnan(s.tableZ) ? zmin : s.tableZ;
    g_table.kappa = s.tableKappa;
    g_table.w = s.weight.size() == n ? s.weight : VectorXd::Zero(n);
    g_table.r = rad;
    g_table.scale = 1;
    std::vector<double> ws(g_table.w.data(), g_table.w.data() + n);
    std::nth_element(ws.begin(), ws.begin() + n / 2, ws.end());
    if(ws[n / 2] > 0) sRun.forceTol = std::min(s.forceTol, 0.05 * ws[n / 2]);
    std::cout << "table: on from the start, part weighs " << 1000 * g_table.w.sum() / 9.81
              << " g, settle tolerance " << sRun.forceTol << " N" << std::endl;
  }
  if(!s.hoop.empty())
  {
    g_fixed.assign(X.size(), 0);
    for(int v : s.hoop) { g_fixed[3 * v] = g_fixed[3 * v + 1] = g_fixed[3 * v + 2] = 1; X(3 * v + 2) = s.V(v, 2); }
    std::cout << "hoop: " << s.hoop.size() << " edge vertices clamped" << std::endl;
  }
  // in-plane scale of the hoop edge (and of the fabric's rest shape) at release fraction r
  auto hoopScale = [&](double r, double stretch) { return (1 + s.hoopTension * r) / (1 + stretch * r); };
  for(int k = 1; k <= s.steps; ++k)
  {
    double r = double(k) / s.steps;
    if(!s.hoop.empty())
    {
      // The hoop edge follows the fabric as it relaxes. Scale everything in-plane by the same factor as a
      // starting guess (the fabric stays stress-free, the resin is squeezed and then buckles out of plane).
      double rp = double(k - 1) / s.steps;
      double fx = hoopScale(r, s.sx) / hoopScale(rp, s.sx), fy = hoopScale(r, s.sy) / hoopScale(rp, s.sy);
      for(int i = 0; i < X.size() / 3; ++i) { X(3 * i) *= fx; X(3 * i + 1) *= fy; }
      for(int v : s.hoop)
      {
        X(3 * v) = s.V(v, 0) * hoopScale(r, s.sx);
        X(3 * v + 1) = s.V(v, 1) * hoopScale(r, s.sy);
        X(3 * v + 2) = s.V(v, 2);
      }
    }
    g_pushOn = !s.push.empty();
    if(g_pushOn && k == s.steps)
    {
      // last step: first settle with the push still on, then let go
      Model Mp = buildModel(s, r);
      int itp; double gnp;
      solve(Mp, X, sRun, itp, gnp);
      std::cout << "push: released after " << itp << " iterations" << std::endl;
      g_pushOn = false;
    }
    Model M = buildModel(s, r);
    int it; double gn;
    Scene sStep = sRun;
    if(k == s.steps) sStep.maxNewton = 4 * sRun.maxNewton; // let the final shape settle properly
    bool ok = solve(M, X, sStep, it, gn);
    if(std::getenv("SIM_SNAPSHOTS")) writeObj(prefix + "_step" + std::to_string(k) + ".obj", X, s.F);
    allOk = ok; // what matters is that the final (fully released) state settled
    worstForce = std::max(worstForce, g_lastMaxForce);
    std::cout << "release " << int(100 * r) << "%  newton " << it << "  |g| " << gn << "  E " << M.energy(X)
              << "  contacts " << g_contact.count(X) << (g_table.enabled ? "  touching table " + std::to_string(g_table.touching(X)) : std::string())
              << (ok ? "" : "  (not converged)") << std::endl;
  }
  if(s.table)
  {
    for(int i = 0; i < X.size() / 3; ++i) X(3 * i + 2) -= g_table.zt; // table at z = 0
  }
  double sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
  writeObj(prefix + ".obj", X, s.F);
  if(g_contact.enabled)
    std::cout << "contact: " << g_contact.count(X) << " touching points, closest approach "
              << g_contact.closest(X) << " of contact distance\n";
  std::cout << "largest leftover force " << g_lastMaxForce << " N\n";
  std::cout << (allOk ? "converged" : "WARNING: final state did not fully settle") << " in " << sec << " s\n";
  return allOk ? 0 : 2;
}
