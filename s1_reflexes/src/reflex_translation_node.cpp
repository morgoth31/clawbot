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
#include "sensor_msgs/msg/imu.hpp"
#include "std_msgs/msg/bool.hpp"
#include "std_msgs/msg/float32.hpp"
#include "std_msgs/msg/int32_multi_array.hpp"
#include "rclcpp/rclcpp.hpp"
#include "s1_reflexes/commands.hpp"
#include "s1_reflexes/distance.hpp"
#include "s1_reflexes/gabarit_urdf.hpp"
#include "s1_reflexes/validite.hpp"
#include "s1_reflexes/translation.hpp"
#include "sensor_msgs/msg/laser_scan.hpp"
#include "std_msgs/msg/string.hpp"

namespace s1_reflexes {

class ReflexeTranslation : public rclcpp::Node {
 public:
  ReflexeTranslation() : Node("reflex_translation") {
    // Dimensions de la carrosserie, en repère base_link. Valeurs de l'URDF commun
    // (`urdf/clawbot.urdf.xacro`, boîte du châssis) : avant 0,1522 m, arrière -0,1547 m,
    // flanc 0,1267 m. Le lancement les recalcule depuis la description ; ces valeurs ne sont
    // qu'un repli, et un test vérifie qu'elles correspondent bien à l'URDF.
    carre_.avant_m = declare_parameter("gabarit_avant_m", gabarit_urdf::kAvantM);
    carre_.arriere_m = declare_parameter("gabarit_arriere_m", gabarit_urdf::kArriereM);
    carre_.demi_largeur_m = declare_parameter("gabarit_demi_largeur_m", gabarit_urdf::kDemiLargeurM);
    carre_.offset_lidar_m = declare_parameter("offset_lidar_m", gabarit_urdf::kOffsetLidarM);
    // Le rayon balayé en rotation se mesure depuis le LiDAR : on garde la plus grande
    // demi-longueur, avant ou arrière.
    gabarit_ = std::max(carre_.avant_m, std::abs(carre_.arriere_m));
    gabarit_largeur_ = carre_.demi_largeur_m;
    offset_lidar_ = carre_.offset_lidar_m;
    modele_.margin_m = declare_parameter("marge_m", 0.05);
    modele_.reaction_s = declare_parameter("reaction_s", 0.35);
    fraicheur_s_ = declare_parameter("fraicheur_scan_s", 0.5);
    delai_consigne_s_ = declare_parameter("delai_consigne_s", 0.3);
    // En observation (défaut), le nœud ne publie que sa décision. En mode actif, il prend la
    // sortie /cmd_vel_safe : S1 doit alors être remappé ailleurs, sinon deux éditeurs se
    // disputent le topic et le résultat n'est plus attribuable.
    pilote_ = declare_parameter("pilote", false);
    // Validité des mesures : une grandeur absente réduit l'allure, elle ne vaut jamais zéro.
    limites_.vitesse_reduite_m_s = declare_parameter("vitesse_reduite_m_s", 0.10);
    limites_.imu_perimee_s = declare_parameter("imu_perimee_s", 0.50);
    limites_.tension_perimee_s = declare_parameter("tension_perimee_s", 0.50);
    limites_.tension_min_v = declare_parameter("tension_min_v", 10.5);
    limites_.tension_basse_s = declare_parameter("tension_basse_s", 2.0);
    limites_.inclinaison_max_rad =
        declare_parameter("inclinaison_max_deg", 12.0) * 3.14159265358979323846 / 180.0;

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
    sub_imu_ = create_subscription<sensor_msgs::msg::Imu>(
        "/imu/data_raw", rclcpp::SensorDataQoS(), [this](sensor_msgs::msg::Imu::SharedPtr m) {
          // L'inclinaison vient de l'ACCÉLÉROMÈTRE, pas du quaternion. La carte du robot ne
          // remplit pas `orientation` : elle vaut zéro en permanence, donc l'anti-bascule
          // mesurait 0° quel que soit l'angle réel. Gazebo masquait le défaut, son IMU
          // remplissant le quaternion.
          const auto& a = m->linear_acceleration;
          const double norme = std::sqrt(a.x * a.x + a.y * a.y + a.z * a.z);
          if (std::isfinite(norme) && norme > 1e-6) {
            roulis_ = std::atan2(a.y, a.z);
            tangage_ = std::atan2(-a.x, std::hypot(a.y, a.z));
            imu_recue_ = std::chrono::steady_clock::now();
          } else {
            // Accéléromètre muet : on ne garde pas la dernière valeur comme si elle était
            // fraîche — l'âge de l'IMU fera réduire l'allure.
            roulis_.reset();
            tangage_.reset();
          }
          // Le gyroscope sert de contrôle de cohérence : une vitesse angulaire forte alors
          // que l'accéléromètre annonce un robot d'aplomb n'est pas un robot d'aplomb.
          const auto& w = m->angular_velocity;
          if (std::isfinite(w.x) && std::isfinite(w.y) &&
              std::hypot(w.x, w.y) > limites_.gyro_max_rad_s) {
            roulis_.reset();
            tangage_.reset();
          }
        });
    sub_tension_ = create_subscription<std_msgs::msg::Float32>(
        "/voltage", 10, [this](std_msgs::msg::Float32::SharedPtr m) {
          tension_ = m->data;
          tension_recue_ = std::chrono::steady_clock::now();
          if (m->data < limites_.tension_min_v) {
            if (!debut_tension_basse_) {
              debut_tension_basse_ = tension_recue_;
            }
          } else {
            debut_tension_basse_.reset();
          }
        });
    // Arrêt d'urgence : SORTIE PRIORITAIRE. L'ancien arbitre l'écoutait ; depuis que sa
    // sortie est détournée vers /s1/legacy/cmd_vel_safe, plus personne ne coupait la base.
    // Mesuré : un `stop_robot` pendant un trajet Nav2 laissait /cmd_vel_safe non nul. Une
    // consigne de Nav2, d'Hermes ou de la manette continuait donc d'être exécutée.
    // QoS identique à l'autorité : verrouillée, fiable, donc un `true` publié avant le
    // démarrage est tout de même reçu.
    rclcpp::QoS qos_verrou(1);
    qos_verrou.transient_local().reliable();
    sub_estop_ = create_subscription<std_msgs::msg::Bool>(
        "/safety/estop", qos_verrou, [this](std_msgs::msg::Bool::SharedPtr m) {
          const bool etait = estop_;
          estop_ = m->data;
          if (estop_ && !etait) {
            RCLCPP_WARN(get_logger(), "ARRÊT D'URGENCE : sortie forcée à zéro");
            if (pilote_ && pub_cmd_) {
              pub_cmd_->publish(geometry_msgs::msg::Twist{});   // sans attendre le prochain scan
            }
            tick(false);
          } else if (!estop_ && etait) {
            RCLCPP_INFO(get_logger(), "arrêt d'urgence relâché");
          }
        });
    sub_servo_ = create_subscription<std_msgs::msg::Int32MultiArray>(
        "/arm/servo_angles", 10, [this](std_msgs::msg::Int32MultiArray::SharedPtr m) {
          if (m->data.empty()) {
            servo_deg_.reset();  // un tableau vide n'est pas un angle à zéro
            return;
          }
          // Tous les angles comptent, et -1 est le code d'invalidité émis par
          // `capteurs_factices` : l'accepter comme une position rendait le servo 3 en panne
          // invisible. Un seul angle invalide invalide la lecture.
          for (const auto& angle : m->data) {
            if (angle < 0 || angle > 270) {
              servo_deg_.reset();
              return;
            }
          }
          servo_deg_ = static_cast<double>(m->data.front());
        });
    // Le calcul est piloté par l'arrivée du scan (réaction = temps de calcul, pas un
    // créneau d'horloge), et un garde-fou de 10 ms recalcule pour faire expirer une
    // consigne ou constater un scan périmé même si plus aucun scan n'arrive.
    timer_ = create_wall_timer(std::chrono::milliseconds(10), [this] { tick(false); });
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
    tick(true);
  }

  static constexpr std::size_t kNbSources = 4;

  double age_s(std::chrono::steady_clock::time_point quand) const {
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - quand).count();
  }

  void tick(bool depuis_scan) {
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

    // Couloir : le rectangle réel balayé dans la direction demandée, quelle qu'elle soit
    // (axe ou diagonale). Les quatre secteurs ne servent plus qu'à l'affichage : ils ne
    // couvrent ni la largeur du robot ni l'arrière complet.
    MotifRefus motif = MotifRefus::aucun;
    if (balayage_ && (vx != 0.0 || vy != 0.0)) {
      c.corridor_m = distance_libre(*balayage_, carre_, vx, vy,
                                    modele_.margin_m, &motif);
    } else {
      c.corridor_m.reset();
    }
    corridor_mesure_ = c.corridor_m;
    motif_couloir_ = motif;

    // Rotation : volume différent, donc jugement différent. Un tour engage tout le disque
    // balayé ; le couloir ne dit rien de ce qui est derrière ou sur les côtés.
    const bool rotation_demandee = std::abs(wz) > 1e-9;
    std::optional<bool> rotation_libre;
    if (rotation_demandee) {
      rotation_libre = c.scan_fresh && balayage_.has_value() &&
                       rotation_possible(*balayage_, gabarit_, gabarit_largeur_, offset_lidar_,
                                         modele_.margin_m);
    }

    // Validité des mesures : plafond d'allure, jamais une valeur inventée.
    Mesures mesures;
    mesures.age_imu_s = age_s(imu_recue_);
    mesures.roulis_rad = roulis_;
    mesures.tangage_rad = tangage_;
    mesures.age_tension_s = age_s(tension_recue_);
    mesures.tension_v = tension_;
    mesures.duree_tension_basse_s = debut_tension_basse_ ? age_s(*debut_tension_basse_) : 0.0;
    mesures.servo_deg = servo_deg_;
    const double demande_norme = std::hypot(vx, vy);
    validation_ = valider_mesures(mesures, limites_, demande_norme);

    auto decision = estop_ ? TranslationDecision{0.0, 0.0, TranslationStatus::estop}
                           : evaluate_translation(vx, vy, c, modele_);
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

    // Le plafond s'applique à la sortie, pas au jugement : la géométrie a été évaluée sur
    // la vitesse demandée (donc plus sévèrement), et la rotation tombe avec l'arrêt.
    const double facteur =
        demande_norme > 0.0
            ? std::min(1.0, validation_.vitesse_max_m_s / demande_norme)
            : 1.0;
    // Une rotation pure n'a aucune demande linéaire : son plafond de vitesse est donc nul
    // sans que rien n'interdise de tourner. Seul un arrêt imposé par la mesure coupe le
    // lacet — sinon la garde de tension ou d'IMU ci-dessus éteindrait la rotation.
    if (validation_.arret_impose || estop_) {
      wz_sortie = 0.0;
    }
    const double cmd_vx = decision.vx * facteur;
    const double cmd_vy = decision.vy * facteur;

    // On publie à chaque scan (la réaction suit la mesure) et, hors scan, seulement si la
    // décision change. Publier en boucle une consigne identique ne servirait à rien et
    // ferait avancer la rampe du pilote matériel au rythme de notre horloge, pas du sien.
    const bool change = !publie_une_fois_ || decision.status != publie_.status ||
                        std::abs(cmd_vx - publie_.vx) > 1e-9 ||
                        std::abs(cmd_vy - publie_.vy) > 1e-9 ||
                        std::abs(wz_sortie - publie_.wz) > 1e-9 ||
                        validation_.alertes != publie_.alertes ||
                        (choix ? choix->source : Source::skill) != publie_.source;
    if (depuis_scan || change) {
      publie_une_fois_ = true;
      publie_ = {decision.status, cmd_vx, cmd_vy, wz_sortie, validation_.alertes,
                 choix ? choix->source : Source::skill};

      std::string json = "{";
      json += "\"status\":\"" + std::string(nom(decision.status)) + "\",";
      json += "\"vx\":" + nombre(cmd_vx) + ",\"vy\":" + nombre(cmd_vy) + ",";
      json += "\"demande_vx\":" + nombre(vx) + ",\"demande_vy\":" + nombre(vy) + ",";
      json += "\"demande_wz\":" + nombre(wz) + ",\"wz\":" + nombre(wz_sortie) + ",";
      json += "\"rotation_libre\":" +
              std::string(rotation_libre && *rotation_libre ? "true" : "false") + ",";
      json += "\"front_m\":" + nombre(c.front_m) + ",\"rear_m\":" + nombre(c.rear_m) + ",";
      json += "\"left_m\":" + nombre(c.left_m) + ",\"right_m\":" + nombre(c.right_m) + ",";
      json += "\"corridor_m\":" + nombre(corridor_mesure_) + ",";
      json += "\"age_scan_s\":" + nombre(age_scan) + ",";
      json += "\"age_consigne_s\":" + nombre(age_consigne) + ",";
      json += "\"source\":\"" + std::string(choix ? nom(choix->source) : "aucune") + "\",";
      json += "\"vitesse_max_m_s\":" + nombre(validation_.vitesse_max_m_s) + ",";
      json += "\"motif_couloir\":\"" + std::string(s1_reflexes::nom(motif_couloir_)) + "\",";
      json += "\"estop\":" + std::string(estop_ ? "true" : "false") + ",";
      json += "\"alertes\":" + std::to_string(validation_.alertes) + "}";
      std_msgs::msg::String msg;
      msg.data = json;
      pub_->publish(msg);

      if (pilote_ && pub_cmd_) {
        // Sortie réelle : la vitesse décidée, jamais la vitesse demandée.
        geometry_msgs::msg::Twist cmd;
        cmd.linear.x = cmd_vx;
        cmd.linear.y = cmd_vy;
        cmd.angular.z = wz_sortie;
        pub_cmd_->publish(cmd);
      }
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
      case TranslationStatus::estop: return "estop";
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

  double gabarit_{0.1547};
  double gabarit_largeur_{0.1267};
  double offset_lidar_{0.10478};
  GabaritCarre carre_{0.1522, -0.1547, 0.1267, 0.10478};
  MotifRefus motif_couloir_{MotifRefus::aucun};
  bool estop_{false};
  StopModel modele_{0.05, 0.35};
  double fraicheur_s_{0.5};
  double delai_consigne_s_{0.3};

  std::optional<Balayage> balayage_;
  std::chrono::steady_clock::time_point scan_recu_{};
  // Pas d'initialisation par accolades : le constructeur de Twist est explicite, et les
  // éléments sont de toute façon construits à zéro par leur constructeur par défaut.
  Limites limites_{};
  Validation validation_{};
  std::optional<double> roulis_{};
  std::optional<double> tangage_{};
  std::chrono::steady_clock::time_point imu_recue_{};
  std::optional<double> tension_{};
  std::chrono::steady_clock::time_point tension_recue_{};
  std::optional<std::chrono::steady_clock::time_point> debut_tension_basse_{};
  std::optional<double> servo_deg_{};

  std::array<geometry_msgs::msg::Twist, kNbSources> consignes_;
  std::array<std::chrono::steady_clock::time_point, kNbSources> recues_{};

  // Dernière décision publiée : sert à ne publier que ce qui change hors scan.
  struct Publiee {
    TranslationStatus status;
    double vx;
    double vy;
    double wz;
    unsigned alertes;
    Source source;
  };
  Publiee publie_{};
  bool publie_une_fois_{false};

  bool pilote_{false};
  std::optional<double> corridor_mesure_{};
  std::string dernier_{};
  double dernier_vx_{0.0};
  double dernier_wz_{0.0};

  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr pub_;
  rclcpp::Publisher<geometry_msgs::msg::Twist>::SharedPtr pub_cmd_;
  rclcpp::Subscription<sensor_msgs::msg::LaserScan>::SharedPtr sub_scan_;
  std::array<rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr, kNbSources> subs_{};
  rclcpp::Subscription<sensor_msgs::msg::Imu>::SharedPtr sub_imu_;
  rclcpp::Subscription<std_msgs::msg::Float32>::SharedPtr sub_tension_;
  rclcpp::Subscription<std_msgs::msg::Int32MultiArray>::SharedPtr sub_servo_;
  rclcpp::Subscription<std_msgs::msg::Bool>::SharedPtr sub_estop_;
  rclcpp::TimerBase::SharedPtr timer_;
};

}  // namespace s1_reflexes

int main(int argc, char** argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<s1_reflexes::ReflexeTranslation>());
  rclcpp::shutdown();
  return 0;
}