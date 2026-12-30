// Réflexe de translation en observation : il décide, il ne pilote pas encore.
//
// Tant que S1 n'est pas remplacé, ce nœud lit exactement les mêmes entrées que S1
// (/scan et la consigne du skill), applique la décision pure `evaluate_translation`, et
// publie son verdict sur /s1/reflex/decision. Il n'écrit jamais sur /cmd_vel_safe :
// un réflexe qui n'a pas démontré qu'il protège mieux ne prend pas la main.
//
// La comparaison avec l'état de S1 (/safety/state) est ce qui décidera du remplacement.

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cmath>
#include <memory>
#include <optional>
#include <string>

#include "geometry_msgs/msg/twist.hpp"
#include "rclcpp/rclcpp.hpp"
#include "s1_reflexes/commands.hpp"
#include "s1_reflexes/distance.hpp"
#include "s1_reflexes/translation.hpp"
#include "sensor_msgs/msg/laser_scan.hpp"
#include "std_msgs/msg/string.hpp"

namespace s1_reflexes {

class ReflexeTranslation : public rclcpp::Node {
 public:
  ReflexeTranslation() : Node("reflex_translation") {
    gabarit_ = declare_parameter("gabarit_demi_longueur_m", 0.145);
    gabarit_largeur_ = declare_parameter("gabarit_demi_largeur_m", 0.080);
    // Déport du LiDAR devant le centre du gabarit : une rotation balaie un disque dont le
    // rayon se mesure depuis le LiDAR, pas depuis le centre (défaut n°3 du §4).
    offset_lidar_ = declare_parameter("offset_lidar_m", 0.105);
    modele_.margin_m = declare_parameter("marge_m", 0.05);
    modele_.reaction_s = declare_parameter("reaction_s", 0.35);
    fraicheur_s_ = declare_parameter("fraicheur_scan_s", 0.5);
    delai_consigne_s_ = declare_parameter("delai_consigne_s", 0.3);
    // En observation (défaut), le nœud ne publie que sa décision. En mode actif, il prend la
    // sortie /cmd_vel_safe : S1 doit alors être remappé ailleurs, sinon deux éditeurs se
    // disputent le topic et le résultat n'est plus attribuable.
    pilote_ = declare_parameter("pilote", false);

    pub_ = create_publisher<std_msgs::msg::String>("/s1/reflex/decision", 10);
    if (pilote_) {
      pub_cmd_ = create_publisher<geometry_msgs::msg::Twist>("/cmd_vel_safe", 10);
    }
    sub_scan_ = create_subscription<sensor_msgs::msg::LaserScan>(
        "/scan", rclcpp::SensorDataQoS(),
        [this](sensor_msgs::msg::LaserScan::SharedPtr m) { sur_scan(*m); });
    // Quatre sources, dans l'ordre de priorité du §4 : manette, Hermes, Nav2, skills.
    // Chacune est mémorisée avec son instant de réception ; le choix et l'expiration se
    // font dans `choisir_consigne`, testé à part.
    const std::array<std::string, kNbSources> sujets = {
        "/cmd_vel/teleop", "/cmd_vel/hermes", "/cmd_vel/nav", "/cmd_vel/skill"};
    for (std::size_t i = 0; i < kNbSources; ++i) {
      subs_[i] = create_subscription<geometry_msgs::msg::Twist>(
          sujets[i], 10, [this, i](geometry_msgs::msg::Twist::SharedPtr m) {
            consignes_[i] = *m;
            recues_[i] = std::chrono::steady_clock::now();
          });
    }
    timer_ = create_wall_timer(std::chrono::milliseconds(50), [this] { tick(); });
    RCLCPP_INFO(get_logger(),
                "réflexe de translation %s : marge %.2f m, réaction %.2f s, gabarit %.3f x %.3f m",
                pilote_ ? "ACTIF (il publie /cmd_vel_safe)" : "en observation",
                modele_.margin_m, modele_.reaction_s, gabarit_, gabarit_largeur_);
  }

 private:
  void sur_scan(const sensor_msgs::msg::LaserScan& m) {
    auto b = Balayage{};
    b.ranges.assign(m.ranges.begin(), m.ranges.end());
    b.angle_min_rad = m.angle_min;
    b.angle_increment_rad = m.angle_increment;
    b.min_portee = m.range_min > 0.0f ? std::optional<double>(m.range_min) : std::nullopt;
    b.max_portee = m.range_max > 0.0f ? std::optional<double>(m.range_max) : std::nullopt;
    balayage_ = std::move(b);
    scan_recu_ = std::chrono::steady_clock::now();
  }

  static constexpr std::size_t kNbSources = 4;

  double age_s(std::chrono::steady_clock::time_point quand) const {
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - quand).count();
  }

  void tick() {
    const double age_scan = age_s(scan_recu_);

    Clearances c;
    c.scan_fresh = age_scan <= fraicheur_s_ && balayage_.has_value();
    if (balayage_) {
      const auto avant = portee_min_secteur(*balayage_, {-0.35, 0.35});
      const auto arriere = portee_min_secteur(*balayage_, {3.14159 - 0.35, 3.14159});
      const auto gauche = portee_min_secteur(*balayage_, {1.22, 1.92});
      const auto droite = portee_min_secteur(*balayage_, {-1.92, -1.22});
      c.front_m = degagement_depuis_bord(avant, gabarit_);
      c.rear_m = degagement_depuis_bord(arriere, gabarit_);
      c.left_m = degagement_depuis_bord(gauche, gabarit_largeur_);
      c.right_m = degagement_depuis_bord(droite, gabarit_largeur_);
    }

    // Quelle consigne commande ? La plus prioritaire encore fraîche, ou aucune. Pas de
    // consigne fraîche : le réflexe ne demande rien (stationnaire), même si un obstacle est
    // là. Le silence n'est pas un ordre de mouvement.
    std::array<Consigne, kNbSources> sources{};
    for (std::size_t i = 0; i < kNbSources; ++i) {
      sources[i] = Consigne{consignes_[i].linear.x, consignes_[i].linear.y,
                            consignes_[i].angular.z, age_s(recues_[i])};
    }
    const auto choix = choisir_consigne(sources, delai_consigne_s_);
    const double vx = choix ? choix->vx : 0.0;
    const double vy = choix ? choix->vy : 0.0;
    const double wz = choix ? choix->wz : 0.0;
    const double age_consigne = choix ? sources[static_cast<std::size_t>(choix->source)].age_s : -1.0;

    // Translation combinée : on mesure le couloir dans la direction réellement demandée,
    // avec le retrait du gabarit projeté sur ce cap. Sans cette mesure, la décision reste
    // « je ne peux pas juger » — jamais « libre ».
    if (balayage_ && vx != 0.0 && vy != 0.0) {
      const double cap = std::atan2(vy, vx);
      const auto portee = degagement_directionnel(*balayage_, cap, 0.44);  // ± 25°
      const double retrait = retrait_gabarit(cap, gabarit_, gabarit_largeur_);
      c.corridor_m = degagement_depuis_bord(portee, retrait);
      corridor_mesure_ = c.corridor_m;
    } else {
      corridor_mesure_.reset();
    }

    // Rotation : volume différent, donc jugement différent. Un tour engage tout le disque
    // balayé ; le couloir ne dit rien de ce qui est derrière ou sur les côtés.
    const bool rotation_demandee = std::abs(wz) > 1e-9;
    std::optional<bool> rotation_libre;
    if (rotation_demandee) {
      rotation_libre = c.scan_fresh && balayage_.has_value() &&
                       rotation_possible(*balayage_, gabarit_, gabarit_largeur_, offset_lidar_,
                                         modele_.margin_m);
    }

    auto decision = evaluate_translation(vx, vy, c, modele_);
    double wz_sortie = 0.0;
    if (rotation_demandee) {
      const auto rot = evaluate_rotation(wz, rotation_libre.value_or(false), c);
      wz_sortie = rot.wz;
      // Translation et rotation demandées ensemble : les deux volumes doivent être libres,
      // sinon rien ne sort. Une composante refusée ne s'exécute pas « en attendant ».
      if (rot.status != TranslationStatus::allowed) {
        decision = TranslationDecision{0.0, 0.0, rot.status};
      } else if (decision.status == TranslationStatus::stationary) {
        decision = TranslationDecision{0.0, 0.0, TranslationStatus::allowed};
      } else if (decision.status != TranslationStatus::allowed) {
        wz_sortie = 0.0;
      }
    }

    std::string json = "{";
    json += "\"status\":\"" + std::string(nom(decision.status)) + "\",";
    json += "\"vx\":" + nombre(decision.vx) + ",\"vy\":" + nombre(decision.vy) + ",";
    json += "\"demande_vx\":" + nombre(vx) + ",\"demande_vy\":" + nombre(vy) + ",";
    json += "\"demande_wz\":" + nombre(wz) + ",\"wz\":" + nombre(wz_sortie) + ",";
    json += "\"rotation_libre\":" + std::string(rotation_libre && *rotation_libre ? "true" : "false")
            + ",";
    json += "\"front_m\":" + nombre(c.front_m) + ",\"rear_m\":" + nombre(c.rear_m) + ",";
    json += "\"left_m\":" + nombre(c.left_m) + ",\"right_m\":" + nombre(c.right_m) + ",";
    json += "\"corridor_m\":" + nombre(corridor_mesure_) + ",";
    json += "\"age_scan_s\":" + nombre(age_scan) + ",";
    json += "\"age_consigne_s\":" + nombre(age_consigne) + ",";
    json += "\"source\":\"" + std::string(choix ? nom(choix->source) : "aucune") + "\"}";
    std_msgs::msg::String msg;
    msg.data = json;
    pub_->publish(msg);

    if (pilote_ && pub_cmd_) {
      // Sortie réelle : la vitesse décidée, jamais la vitesse demandée.
      geometry_msgs::msg::Twist cmd;
      cmd.linear.x = decision.vx;
      cmd.linear.y = decision.vy;
      cmd.angular.z = wz_sortie;
      pub_cmd_->publish(cmd);
    }

    if (nom(decision.status) != dernier_ || std::abs(vx - dernier_vx_) > 1e-6 ||
        std::abs(wz - dernier_wz_) > 1e-6) {
      RCLCPP_INFO(get_logger(), "décision %s (demande %.2f m/s, %.2f rad/s, avant %.3f m)",
                  nom(decision.status), vx, wz, c.front_m.value_or(-1.0));
      dernier_ = nom(decision.status);
      dernier_vx_ = vx;
      dernier_wz_ = wz;
    }
  }

  static const char* nom(TranslationStatus s) {
    switch (s) {
      case TranslationStatus::allowed: return "allowed";
      case TranslationStatus::stationary: return "stationary";
      case TranslationStatus::invalid_input: return "invalid_input";
      case TranslationStatus::stale_scan: return "stale_scan";
      case TranslationStatus::unknown_corridor: return "unknown_corridor";
      case TranslationStatus::obstacle: return "obstacle";
      case TranslationStatus::needs_combined_sweep: return "needs_combined_sweep";
    }
    return "inconnu";
  }

  static const char* nom(Source s) {
    switch (s) {
      case Source::manette: return "manette";
      case Source::hermes: return "hermes";
      case Source::nav2: return "nav2";
      case Source::skill: return "skill";
    }
    return "inconnue";
  }

  static std::string nombre(const std::optional<double>& v) {
    return v ? nombre(*v) : std::string("null");
  }

  static std::string nombre(double v) {
    if (!std::isfinite(v)) {
      return "null";
    }
    char tampon[32];
    std::snprintf(tampon, sizeof(tampon), "%.4f", v);
    return tampon;
  }

  double gabarit_{0.145};
  double gabarit_largeur_{0.080};
  double offset_lidar_{0.105};
  StopModel modele_{0.05, 0.35};
  double fraicheur_s_{0.5};
  double delai_consigne_s_{0.3};

  std::optional<Balayage> balayage_;
  std::chrono::steady_clock::time_point scan_recu_{};
  // Pas d'initialisation par accolades : le constructeur de Twist est explicite, et les
  // éléments sont de toute façon construits à zéro par leur constructeur par défaut.
  std::array<geometry_msgs::msg::Twist, kNbSources> consignes_;
  std::array<std::chrono::steady_clock::time_point, kNbSources> recues_{};

  bool pilote_{false};
  std::optional<double> corridor_mesure_{};
  std::string dernier_{};
  double dernier_vx_{0.0};
  double dernier_wz_{0.0};

  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr pub_;
  rclcpp::Publisher<geometry_msgs::msg::Twist>::SharedPtr pub_cmd_;
  rclcpp::Subscription<sensor_msgs::msg::LaserScan>::SharedPtr sub_scan_;
  std::array<rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr, kNbSources> subs_{};
  rclcpp::TimerBase::SharedPtr timer_;
};

}  // namespace s1_reflexes

int main(int argc, char** argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<s1_reflexes::ReflexeTranslation>());
  rclcpp::shutdown();
  return 0;
}
