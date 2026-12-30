#include "s1_reflexes/translation.hpp"

#include <cstdlib>
#include <iostream>
#include <limits>

using s1_reflexes::Clearances;
using s1_reflexes::StopModel;
using s1_reflexes::TranslationStatus;
using s1_reflexes::evaluate_translation;

int main() {
  using Status = TranslationStatus;
  const StopModel model{0.05, 0.35};
  const Clearances front_wall{true, 0.05, 0.80, 0.60, 0.60};
  int passed = 0;
  int failed = 0;
  const auto check = [&](const char* name, double vx, double vy,
                         const Clearances& c, const StopModel& m,
                         Status expected, double x, double y) {
    const auto decision = evaluate_translation(vx, vy, c, m);
    if (decision.status == expected && decision.vx == x && decision.vy == y) {
      ++passed;
    } else {
      std::cerr << "FAIL: " << name << '\n';
      ++failed;
    }
  };
  check("front wall blocks approach", .2, 0., front_wall, model, Status::obstacle, 0., 0.);
  check("front wall does not block clear reverse", -.2, 0., front_wall, model, Status::allowed, -.2, 0.);
  check("clear lateral corridor", 0., .2, front_wall, model, Status::allowed, 0., .2);
  auto c = front_wall;
  c.rear_m.reset();
  check("unknown rear is not clear", -.2, 0., c, model, Status::unknown_corridor, 0., 0.);
  c.rear_m = .04;
  check("rear obstacle blocks reverse", -.2, 0., c, model, Status::obstacle, 0., 0.);
  c = front_wall;
  c.left_m = .04;
  check("left obstacle blocks left", 0., .2, c, model, Status::obstacle, 0., 0.);
  check("left obstacle allows clear right", 0., -.2, c, model, Status::allowed, 0., -.2);
  c.right_m.reset();
  check("right corridor unknown", 0., -.2, c, model, Status::unknown_corridor, 0., 0.);
  c = front_wall;
  c.scan_fresh = false;
  check("stale scan blocks even retreat", -.2, 0., c, model, Status::stale_scan, 0., 0.);
  check("stationary on stale scan", 0., 0., c, model, Status::stationary, 0., 0.);
  c = front_wall;
  c.front_m = 2.;
  check("clear forward", .2, 0., c, model, Status::allowed, .2, 0.);
  c.front_m = model.margin_m + model.reaction_s * .2;
  check("exact stopping boundary", .2, 0., c, model, Status::obstacle, 0., 0.);
  c.front_m = .10;
  check("speed dependent clearance: faster blocked", .2, 0., c, model, Status::obstacle, 0., 0.);
  check("speed dependent clearance: slower allowed", .1, 0., c, model, Status::allowed, .1, 0.);
  check("diagonal requires swept envelope", .1, -.1, c, model, Status::needs_combined_sweep, 0., 0.);
  c.front_m = std::numeric_limits<double>::quiet_NaN();
  check("NaN range", .2, 0., c, model, Status::unknown_corridor, 0., 0.);
  c.front_m = std::numeric_limits<double>::infinity();
  check("infinite range not assumed free", .2, 0., c, model, Status::unknown_corridor, 0., 0.);
  c.front_m = -.01;
  check("negative clearance", .2, 0., c, model, Status::unknown_corridor, 0., 0.);
  check("NaN velocity", std::numeric_limits<double>::quiet_NaN(), 0., front_wall, model, Status::invalid_input, 0., 0.);
  check("infinite velocity", 0., std::numeric_limits<double>::infinity(), front_wall, model, Status::invalid_input, 0., 0.);
  check("invalid margin", -.2, 0., front_wall, StopModel{0., .35}, Status::invalid_input, 0., 0.);
  check("invalid reaction time", -.2, 0., front_wall, StopModel{.05, -1.}, Status::invalid_input, 0., 0.);
  check("no observation at boot", .1, 0., Clearances{}, model, Status::stale_scan, 0., 0.);
  check("overflow in stop distance", -std::numeric_limits<double>::max(), 0., front_wall, StopModel{.05, 2.}, Status::invalid_input, 0., 0.);
  std::cout << passed << " passed, " << failed << " failed\n";
  return failed ? EXIT_FAILURE : EXIT_SUCCESS;
}
