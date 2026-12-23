// table.h
// Gravity and a flat table. After the release, the part is turned print-side up, lowered onto a table at
// z = zt, and gravity is switched on. The table pushes back with the same kind of smooth barrier as the
// self-contact: a vertex at height d above the table (d measured from the table to the vertex, which sits at
// the middle of its layer) feels
//
//     b(d) = -kappa (d - r)^2 ln(d / r)      for d < r (r = half the local thickness), 0 otherwise
//
// so the sheet can rest on the table but never pass through it. Gravity is a constant downward force per
// vertex (its share of fabric and resin weight). There is no friction with the table.
#pragma once

#include <Eigen/Core>
#include <Eigen/SparseCore>

#include <algorithm>
#include <cmath>
#include <limits>
#include <vector>

struct TableGravity
{
  bool enabled = false;
  double zt = 0, kappa = 0, scale = 0; // table height, barrier stiffness, gravity scale (0..1)
  Eigen::VectorXd w;                    // weight of each vertex (N)
  Eigen::VectorXd r;                    // contact radius of each vertex (mm)

  static double b(double d, double d0, double k) { return d >= d0 ? 0 : -k * (d - d0) * (d - d0) * std::log(d / d0); }
  static double db(double d, double d0, double k)
  {
    return d >= d0 ? 0 : -k * (2 * (d - d0) * std::log(d / d0) + (d - d0) * (d - d0) / d);
  }
  static double ddb(double d, double d0, double k)
  {
    return d >= d0 ? 0 : -k * (2 * std::log(d / d0) + 4 * (d - d0) / d - (d - d0) * (d - d0) / (d * d));
  }

  double energy(const Eigen::VectorXd &X) const
  {
    if(!enabled) return 0;
    double e = 0;
    for(int i = 0; i < w.size(); ++i)
    {
      double d = X(3 * i + 2) - zt;
      if(d <= 0) return std::numeric_limits<double>::infinity();
      e += scale * w(i) * X(3 * i + 2) + b(d, r(i), kappa);
    }
    return e;
  }
  void gradient(const Eigen::VectorXd &X, Eigen::VectorXd &G) const
  {
    if(!enabled) return;
    for(int i = 0; i < w.size(); ++i) G(3 * i + 2) += scale * w(i) + db(X(3 * i + 2) - zt, r(i), kappa);
  }
  void triplets(const Eigen::VectorXd &X, std::vector<Eigen::Triplet<double>> &T) const
  {
    if(!enabled) return;
    for(int i = 0; i < w.size(); ++i)
    {
      double h = ddb(X(3 * i + 2) - zt, r(i), kappa);
      if(h != 0) T.emplace_back(3 * i + 2, 3 * i + 2, h);
    }
  }
  // Largest fraction of the step dX that keeps every vertex above 20% of its current height over the table.
  double maxStep(const Eigen::VectorXd &X, const Eigen::VectorXd &dX) const
  {
    if(!enabled) return 1;
    double t = 1;
    for(int i = 0; i < w.size(); ++i)
      if(dX(3 * i + 2) < 0) t = std::min(t, 0.8 * (X(3 * i + 2) - zt) / -dX(3 * i + 2));
    return t;
  }
  int touching(const Eigen::VectorXd &X) const
  {
    int n = 0;
    for(int i = 0; i < w.size(); ++i) n += (X(3 * i + 2) - zt < r(i));
    return n;
  }
};
