// Checks discrete-shell bending energy against plate theory D/2 * kappa^2 * Area on a cylinder.
#include <fsim/ElasticShell.h>
#include <fstream>
#include <iostream>
using namespace Eigen;
int main(int argc, char **argv)
{
  // read flat mesh: "nv nf" then vertices then faces
  std::ifstream in(argv[1]);
  int nv, nf; in >> nv >> nf;
  MatrixX3d V(nv, 3); MatrixX3i F(nf, 3);
  for(int i = 0; i < nv; ++i) in >> V(i, 0) >> V(i, 1) >> V(i, 2);
  for(int i = 0; i < nf; ++i) in >> F(i, 0) >> F(i, 1) >> F(i, 2);
  double E = 2000, nu = 0.35, h = 0.2, R = 50;
  fsim::DiscreteShell<> shell(V, F, h, E, nu);
  double A = 0;
  for(int i = 0; i < nf; ++i) A += (V.row(F(i, 1)) - V.row(F(i, 0))).cross(V.row(F(i, 2)) - V.row(F(i, 0))).norm() / 2;
  for(int axis = 0; axis < 2; ++axis)
  {
    VectorXd X(3 * nv);
    for(int i = 0; i < nv; ++i)
    {
      double s = V(i, axis), t = V(i, 1 - axis);
      double a = s / R;
      Vector3d p;
      if(axis == 0) p << R * sin(a), t, R * (1 - cos(a));
      else p << t, R * sin(a), R * (1 - cos(a));
      X.segment<3>(3 * i) = p;
    }
    double D = E * h * h * h / (12 * (1 - nu * nu));
    std::cout << "bend about axis " << axis << ": discrete " << shell.energy(X) << "  plate theory " << D / 2 / R / R * A
              << "\n";
  }
}
