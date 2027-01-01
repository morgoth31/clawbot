// Candidate SIM: autorite de vitesse, enveloppe derivee de la description commune.
// Le cycle de vie et le verrou restent dans safety_arbitrator pendant la migration.

#include <algorithm>
#include <array>
#include <stdexcept>
#include <vector>
#include <chrono>
#include <cstdio>
#include <cmath>
#include <memory>
#include <optional>
#include <string>

#include "geometry_msgs/msg/twist.hpp"
#include "sensor_msgs/msg/imu.hpp"
#include "std_msgs/msg/float32.hpp"
#include "std_msgs/msg/bool.hpp"
#include "s1_reflexes/enveloppe.hpp"
#include "s1_reflexes/autorisation.hpp"
#include "s1_reflexes/attitude.hpp"
#include "s1_reflexes/derogation.hpp"
#include "std_msgs/msg/int32_multi_array.hpp"
#include <cstdlib>

#include "rclcpp/rclcpp.hpp"
#include "s1_reflexes/commands.hpp"
#include "s1_reflexes/distance.hpp"
#include "s1_reflexes/validite.hpp"
#include "s1_reflexes/translation.hpp"
#include "sensor_msgs/msg/laser_scan.hpp"
#include "std_msgs/msg/string.hpp"

namespace s1_reflexes {

class ReflexeTranslation : public rclcpp::Node {
 public:
  ReflexeTranslation() : Node("reflex_translation") {
    enveloppe_.xmin = declare_parameter("gabarit_xmin_m", 0.0);
    enveloppe_.xmax = declare_parameter("gabarit_xmax_m", 0.0);
    enveloppe_.ymin = declare_parameter("gabarit_ymin_m", 0.0);
    enveloppe_.ymax = declare_parameter("gabarit_ymax_m", 0.0);
    enveloppe_.lidar_x = declare_parameter("lidar_x_m", 0.0);
    enveloppe_.lidar_y = declare_parameter("lidar_y_m", 0.0);
    enveloppe_.lidar_yaw = declare_parameter("lidar_yaw_rad", 0.0);
    const auto n = declare_parameter("scan_min_rayons", 360);
    enveloppe_.min_rayons = n >= 2 ? static_cast<std::size_t>(n) : 0;
    enveloppe_.inf_est_absence_echo = declare_parameter("inf_est_absence_echo", false);
    const auto r = declare_parameter("imu_vers_base", std::vector<double>{});
    if (r.size() != 9 || !std::all_of(r.begin(), r.end(), [](double v) { return std::isfinite(v); })) {
      throw std::invalid_argument("rotation IMU -> base absente ou invalide");
    }
    std::copy(r.begin(), r.end(), imu_vers_base_.begin());
    if (!enveloppe_valide(enveloppe_)) throw std::invalid_argument("enveloppe URDF absente");
    permis_timeout_s_ = declare_parameter("permis_timeout_s", 0.25);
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

    const auto qos_stop = rclcpp::QoS(1).reliable().transient_local();
    sub_estop_ = create_subscription<std_msgs::msg::Bool>(
        "/safety/estop", qos_stop, [this](std_msgs::msg::Bool::SharedPtr m) {
          if (autorisation_.signal_estop(m->data)) oublier_consignes();
          tick(false);
        });
    sub_permis_ = create_subscription<std_msgs::msg::String>(
        "/safety/reflex_permit", rclcpp::QoS(1).reliable().durability_volatile(),
        [this](std_msgs::msg::String::SharedPtr m) {
          if (autorisation_.observer(lire_permis(m->data), maintenant_s(), permis_timeout_s_)) {
            // Un permis « bloqué » est republié à chaque cycle de l'arbitre : sans cette garde,
            // il effacerait les consignes vingt fois par seconde et une dérogation ne pourrait
            // jamais faire passer quoi que ce soit.
            if (!registre_.active(maintenant_s())) oublier_consignes();
          }
          tick(false);
        });
    pub_ = create_publisher<std_msgs::msg::String>("/s1/reflex/decision", 10);
    // Dérogation : l'opérateur lève les gardes du réflexe par décision explicite, avec motif et
    // échéance. L'état est latché pour qu'aucun observateur ne puisse ignorer qu'elle est active.
    pub_derogation_ = create_publisher<std_msgs::msg::String>(
        "/safety/derogation_state", rclcpp::QoS(1).reliable().transient_local());
    sub_derogation_ = create_subscription<std_msgs::msg::String>(
        "/safety/derogation", rclcpp::QoS(1).reliable().durability_volatile(),
        [this](std_msgs::msg::String::SharedPtr m) {
          const auto demande = lire_derogation(m->data);
          if (!demande) {
            // Trame illisible : on la trace, on ne coupe pas une dérogation en cours.
            registre_.signaler_refus("demande illisible : champ actif absent");
          } else {
            registre_.accorder(*demande, maintenant_s());
          }
          publier_derogation();
          tick(false);
        });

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
            if (!consigne_autorisee(static_cast<Source>(i), maintenant_s(),
                                    registre_.active(maintenant_s()))) {
              recues_[i] = {};
              consignes_[i] = geometry_msgs::msg::Twist();
              return;
            }
            consignes_[i] = *m;
            recues_[i] = std::chrono::steady_clock::now();
          });
    }
    sub_imu_ = create_subscription<sensor_msgs::msg::Imu>(
        "/imu/data_raw", rclcpp::SensorDataQoS(), [this](sensor_msgs::msg::Imu::SharedPtr m) {
          const auto& a = m->linear_acceleration;
          // Gazebo et la carte publient une acceleration dans le repere du capteur.
          // Le banc doit verifier ce contrat de repere avant toute utilisation HIL.
          const auto inclinaison = inclinaison_gravite(a.x, a.y, a.z, imu_vers_base_);
          roulis_ = inclinaison;
          tangage_ = inclinaison ? std::optional<double>(0.0) : std::nullopt;
          if (inclinaison && *inclinaison > limites_.inclinaison_max_rad) {
            inclinaison_bloquee_ = true;
          } else if (inclinaison && *inclinaison < 8.0 * kDeuxPi / 360.0) {
            inclinaison_bloquee_ = false;
          }
          imu_recue_ = std::chrono::steady_clock::now();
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
    sub_servo_ = create_subscription<std_msgs::msg::Int32MultiArray>(
        "/arm/servo_angles", 10, [this](std_msgs::msg::Int32MultiArray::SharedPtr m) {
          servo_deg_ = servos_complets(m->data) ?
              std::optional<double>(static_cast<double>(m->data.front())) : std::nullopt;
          servo_recu_ = std::chrono::steady_clock::now();
        });
    // Le calcul est piloté par l'arrivée du scan (réaction = temps de calcul, pas un
    // créneau d'horloge), et un garde-fou de 20 ms recalcule pour faire expirer une
    // consigne ou constater un scan périmé même si plus aucun scan n'arrive.
    timer_ = create_wall_timer(std::chrono::milliseconds(20), [this] { tick(false); });
    // Trace de démarrage : elle doit permettre de dire, des semaines plus tard, quel binaire et
    // quelle configuration tournaient. Le journal du Jetson est volatil et plafonné (mesuré le
    // 2027-01-01 : 5 h 30 de rétention), donc cette ligne est la seule preuve durable côté journal ;
    // le commit vient de l'environnement (CLAWBOT_COMMIT), posé par l'unité systemd.
    const char* commit = std::getenv("CLAWBOT_COMMIT");
    RCLCPP_INFO(get_logger(),
                "reflexe %s : commit %s, gabarit [%.4f %.4f]x[%.4f %.4f], lidar_x %.5f, "
                "rayons min %zu, marge %.2f m, reaction %.2f s",
                pilote_ ? "ACTIF (SIM)" : "en observation",
                commit != nullptr ? commit : "inconnu",
                enveloppe_.xmin, enveloppe_.xmax, enveloppe_.ymin, enveloppe_.ymax,
                enveloppe_.lidar_x, enveloppe_.min_rayons,
                modele_.margin_m, modele_.reaction_s);
    // Battement : sans lui, un réflexe au repos n'écrit plus rien et sa trace disparaît avec les
    // segments de journal les plus anciens — constaté sur le robot, où la preuve 4/4 n'existait
    // plus. Un battement par minute suffit à prouver la vie sans noyer le journal.
    battement_ = create_wall_timer(std::chrono::seconds(60), [this] {
      RCLCPP_INFO(get_logger(), "reflexe vivant : status %s, %zu scans, derogation %s",
                  dernier_.empty() ? "aucun" : dernier_.c_str(), scans_recus_,
                  registre_.active(maintenant_s()) ? "active" : "inactive");
    });
  }

 private:
  void sur_scan(const sensor_msgs::msg::LaserScan& m) {
    ++scans_recus_;
    auto b = Balayage{};
    b.ranges.assign(m.ranges.begin(), m.ranges.end());
    b.angle_min_rad = m.angle_min;
    b.angle_increment_rad = m.angle_increment;
    b.min_portee = m.range_min > 0.0f ? std::optional<double>(m.range_min) : std::nullopt;
    b.max_portee = m.range_max > 0.0f ? std::optional<double>(m.range_max) : std::nullopt;
    // Les angles ne sont interprétables que dans le repère déclaré. Les trames
    // scopées de Gazebo sont normalisées par scan_cadre avant ce nœud.
    const double dernier_angle = b.angle_min_rad + b.angle_increment_rad *
        static_cast<double>(b.ranges.empty() ? 0 : b.ranges.size()-1);
    if (m.header.frame_id != "laser_link" || !std::isfinite(m.angle_max) ||
        std::abs(dernier_angle-m.angle_max) > 1.5*std::abs(b.angle_increment_rad)) b.ranges.clear();
    scan_stamp_ns_ = rclcpp::Time(m.header.stamp, get_clock()->get_clock_type()).nanoseconds();
    balayage_ = std::move(b);
    scan_recu_ = std::chrono::steady_clock::now();
    tick(true);
  }

  static constexpr std::size_t kNbSources = 4;

  static double maintenant_s() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
  }
  void oublier_consignes() {
    for (std::size_t i = 0; i < kNbSources; ++i) {
      recues_[i] = {};
      consignes_[i] = geometry_msgs::msg::Twist();
    }
  }

  // Publie l'état de la dérogation à chaque changement de nature, et au minimum quand le
  // réflexe republie sa décision. Un observateur doit pouvoir répondre à « qui a levé quoi,
  // jusqu'à quand » sans interroger le journal du nœud.
  void publier_derogation() {
    const double t = maintenant_s();
    const auto etat = registre_.etat(t);
    static const char* noms[] = {"absente", "active", "expiree", "refusee"};
    std::string json = "{";
    json += "\"etat\":\"" + std::string(noms[static_cast<int>(etat)]) + "\",";
    json += "\"actif\":" + std::string(etat == EtatDerogation::active ? "true" : "false") + ",";
    json += "\"motif\":\"" + registre_.courante().motif + "\",";
    json += "\"emetteur\":\"" + registre_.courante().emetteur + "\",";
    json += "\"refus\":\"" + registre_.courante().refus + "\",";
    json += "\"duree_max_s\":" + nombre(kDerogationMaxS) + ",";
    json += "\"reste_s\":" + nombre(registre_.reste_s(t)) + ",";
    json += "\"activations\":" + std::to_string(registre_.courante().activations) + "}";
    std_msgs::msg::String msg;
    msg.data = json;
    pub_derogation_->publish(msg);
    const std::string cle = json;
    if (cle != derniere_derogation_) {
      derniere_derogation_ = cle;
      RCLCPP_INFO(get_logger(), "derogation %s (reste %.0f s) : %s",
                  noms[static_cast<int>(etat)], registre_.reste_s(t),
                  registre_.courante().motif.c_str());
    }
  }

  double age_s(std::chrono::steady_clock::time_point quand) const {
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - quand).count();
  }

  // Une consigne est acceptée si le permis la couvre, ou si une dérogation l'assume.
  // L'arrêt d'urgence matériel n'est jamais couvert par une dérogation : il vide les consignes.
  bool consigne_autorisee(Source src, double maintenant, bool derogation) {
    if (derogation) return !autorisation_.arret_materiel();
    return autorisation_.permet(src, maintenant, permis_timeout_s_);
  }

  void tick(bool depuis_scan) {
    const double age_scan = age_s(scan_recu_);
    // Une seule lecture de la dérogation par cycle : l'expiration est constatée une fois, et
    // tout ce qui suit voit le même état.
    const bool derogation = registre_.active(maintenant_s());

    Clearances c;  // diagnostics historiques, PAS la décision géométrique
    const double age_acq = (static_cast<double>(get_clock()->now().nanoseconds()) -
                            static_cast<double>(scan_stamp_ns_)) / 1e9;
    c.scan_fresh = age_scan >= 0.0 && age_scan <= fraicheur_s_ && balayage_.has_value() &&
                   scan_stamp_ns_ > 0 && age_acq >= 0.0 && age_acq <= fraicheur_s_;
    if (balayage_) {
      c.front_m = degagement_depuis_bord(portee_min_secteur(*balayage_, {-0.35, 0.35}),
                                         enveloppe_.xmax-enveloppe_.lidar_x);
      c.rear_m = degagement_depuis_bord(degagement_directionnel(*balayage_, kDeuxPi/2, 0.35),
                                        enveloppe_.lidar_x-enveloppe_.xmin);
      c.left_m = degagement_depuis_bord(portee_min_secteur(*balayage_, {1.22, 1.92}),
                                        enveloppe_.ymax-enveloppe_.lidar_y);
      c.right_m = degagement_depuis_bord(portee_min_secteur(*balayage_, {-1.92, -1.22}),
                                         enveloppe_.lidar_y-enveloppe_.ymin);
    }
    // Permis périmé : les consignes cessent d'être valables. Une dérogation active les maintient,
    // sinon elle ne servirait à rien quand l'arbitre est arrêté ou en arrêt protecteur — c'est
    // précisément le cas du banc.
    if (!derogation && !autorisation_.frais(maintenant_s(), permis_timeout_s_)) {
      oublier_consignes();
    }
    // Quelle consigne commande ? La plus prioritaire encore fraîche, ou aucune. Pas de
    // consigne fraîche : le réflexe ne demande rien (stationnaire), même si un obstacle est
    // là. Le silence n'est pas un ordre de mouvement.
    std::array<Consigne, kNbSources> sources{};
    for (std::size_t i = 0; i < kNbSources; ++i) {
      if (!consigne_autorisee(static_cast<Source>(i), maintenant_s(),
                              registre_.active(maintenant_s()))) {
        recues_[i] = {};
        consignes_[i] = geometry_msgs::msg::Twist();
        continue;
      }
      sources[i] = Consigne{consignes_[i].linear.x, consignes_[i].linear.y,
                            consignes_[i].angular.z, age_s(recues_[i])};
    }
    const auto choix = choisir_consigne(sources, delai_consigne_s_);
    const double vx = choix ? choix->vx : 0.0;
    const double vy = choix ? choix->vy : 0.0;
    const double wz = choix ? choix->wz : 0.0;
    const double age_consigne = choix ? sources[static_cast<std::size_t>(choix->source)].age_s : -1.0;

    const auto mouvement = evaluer_enveloppe(balayage_.value_or(Balayage{}), enveloppe_,
                                             modele_, vx, vy, wz, c.scan_fresh);
    const bool rotation_demandee = std::abs(wz) > 1e-9;
    const bool rotation_libre = rotation_demandee && mouvement.status == TranslationStatus::allowed;
    // Validité des mesures : plafond d'allure, jamais une valeur inventée.
    Mesures mesures;
    mesures.age_imu_s = age_s(imu_recue_);
    mesures.roulis_rad = roulis_;
    mesures.tangage_rad = tangage_;
    mesures.age_tension_s = age_s(tension_recue_);
    mesures.tension_v = tension_;
    mesures.duree_tension_basse_s = debut_tension_basse_ ? age_s(*debut_tension_basse_) : 0.0;
    mesures.servo_deg = age_s(servo_recu_) <= 0.5 ? servo_deg_ : std::nullopt;
    const double demande_norme = std::hypot(vx, vy);
    validation_ = valider_mesures(mesures, limites_, demande_norme);

    auto decision = TranslationDecision{mouvement.vx, mouvement.vy, mouvement.status};
    double wz_sortie = mouvement.wz;
    // Candidate SIM: aucune locomotion avec un bras inconnu ou une mesure
    // indispensable perdue. Pas d'extension de la mobilité physique à ce stade.
    if (inclinaison_bloquee_ || !mesures.servo_deg || !roulis_ ||
        mesures.age_imu_s > limites_.imu_perimee_s || !tension_ ||
        !std::isfinite(*tension_) || *tension_ < limites_.tension_min_v ||
        mesures.age_tension_s > limites_.tension_perimee_s) {
      validation_.arret_impose = true;
      decision = {0.0, 0.0, TranslationStatus::invalid_input};
      wz_sortie = 0.0;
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
    if (validation_.arret_impose) {
      wz_sortie = 0.0;
    }
    // Dérogation active : la consigne passe sans les gardes du réflexe — cône frontal, validité
    // des mesures, plafond d'allure. Ce qui reste en amont et n'est jamais levé : le permis
    // d'armement (sans lui, la demande est déjà tombée à zéro) et l'arrêt d'urgence matériel,
    // qui vide les consignes avant ce calcul.
    const double cmd_vx = derogation ? vx
                                     : (validation_.arret_impose ? 0.0 : decision.vx * facteur);
    const double cmd_vy = derogation ? vy
                                     : (validation_.arret_impose ? 0.0 : decision.vy * facteur);
    if (derogation) {
      wz_sortie = wz;
    }

    // Diagnostic sur changement/scan. Sortie vitesse répétée, y compris zéro,
    // pour le backend SIM. Le pilote réel et son watchdog restent à valider.
    const bool change = !publie_une_fois_ || decision.status != publie_.status ||
                        std::abs(cmd_vx - publie_.vx) > 1e-9 ||
                        std::abs(cmd_vy - publie_.vy) > 1e-9 ||
                        std::abs(wz_sortie - publie_.wz) > 1e-9 ||
                        validation_.alertes != publie_.alertes || derogation != publie_.derogation ||
                        (choix ? choix->source : Source::skill) != publie_.source;
    if (depuis_scan || change) {
      publie_une_fois_ = true;
      publie_ = {decision.status, cmd_vx, cmd_vy, wz_sortie, validation_.alertes,
                 choix ? choix->source : Source::skill, derogation};

      std::string json = "{";
      json += "\"status\":\"" + std::string(nom(decision.status)) + "\",";
      json += "\"vx\":" + nombre(cmd_vx) + ",\"vy\":" + nombre(cmd_vy) + ",";
      json += "\"demande_vx\":" + nombre(vx) + ",\"demande_vy\":" + nombre(vy) + ",";
      json += "\"demande_wz\":" + nombre(wz) + ",\"wz\":" + nombre(wz_sortie) + ",";
      json += "\"rotation_libre\":" +
              std::string(rotation_libre ? "true" : "false") + ",";
      json += "\"front_m\":" + nombre(c.front_m) + ",\"rear_m\":" + nombre(c.rear_m) + ",";
      json += "\"left_m\":" + nombre(c.left_m) + ",\"right_m\":" + nombre(c.right_m) + ",";
      json += "\"corridor_m\":" + nombre(std::optional<double>{}) + ",";
      json += "\"age_scan_s\":" + nombre(age_scan) + ",";
      json += "\"age_consigne_s\":" + nombre(age_consigne) + ",";
      json += "\"source\":\"" + std::string(choix ? nom(choix->source) : "aucune") + "\",";
      json += "\"vitesse_max_m_s\":" + nombre(validation_.vitesse_max_m_s) + ",";
      json += "\"derogation\":" + std::string(derogation ? "true" : "false") + ",";
      json += "\"derogation_reste_s\":" + nombre(registre_.reste_s(maintenant_s())) + ",";
      json += "\"derogation_motif\":\"" + registre_.courante().motif + "\",";
      json += "\"alertes\":" + std::to_string(validation_.alertes) + "}";
      std_msgs::msg::String msg;
      msg.data = json;
      pub_->publish(msg);
      // Expiration ou apparition de la dérogation : l'état latché suit immédiatement, sans quoi
      // un observateur lirait « active » après l'échéance.
      if (derogation != derniere_derogation_active_) {
        derniere_derogation_active_ = derogation;
        publier_derogation();
      }
    }
    if (pilote_ && pub_cmd_) {
      geometry_msgs::msg::Twist cmd;
      cmd.linear.x = cmd_vx;
      cmd.linear.y = cmd_vy;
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

  Enveloppe enveloppe_{};
  Autorisation autorisation_{};
  std::array<double, 9> imu_vers_base_{};
  bool inclinaison_bloquee_{false};
  double permis_timeout_s_{0.25};
  StopModel modele_{0.05, 0.35};
  double fraicheur_s_{0.5};
  double delai_consigne_s_{0.3};

  std::optional<Balayage> balayage_;
  std::chrono::steady_clock::time_point scan_recu_{};
  int64_t scan_stamp_ns_{0};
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
  std::chrono::steady_clock::time_point servo_recu_{};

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
    bool derogation;
  };
  Publiee publie_{};
  bool publie_une_fois_{false};

  RegistreDerogations registre_{};
  bool derniere_derogation_active_{false};
  std::string derniere_derogation_{};

  bool pilote_{false};
  std::string dernier_{};
  double dernier_vx_{0.0};
  double dernier_wz_{0.0};

  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr pub_;
  rclcpp::Publisher<std_msgs::msg::String>::SharedPtr pub_derogation_;
  rclcpp::Subscription<std_msgs::msg::String>::SharedPtr sub_derogation_;
  rclcpp::Publisher<geometry_msgs::msg::Twist>::SharedPtr pub_cmd_;
  rclcpp::Subscription<sensor_msgs::msg::LaserScan>::SharedPtr sub_scan_;
  std::array<rclcpp::Subscription<geometry_msgs::msg::Twist>::SharedPtr, kNbSources> subs_{};
  rclcpp::Subscription<sensor_msgs::msg::Imu>::SharedPtr sub_imu_;
  rclcpp::Subscription<std_msgs::msg::Float32>::SharedPtr sub_tension_;
  rclcpp::Subscription<std_msgs::msg::Int32MultiArray>::SharedPtr sub_servo_;
  rclcpp::Subscription<std_msgs::msg::Bool>::SharedPtr sub_estop_;
  rclcpp::Subscription<std_msgs::msg::String>::SharedPtr sub_permis_;
  rclcpp::TimerBase::SharedPtr timer_;
  rclcpp::TimerBase::SharedPtr battement_;
  std::size_t scans_recus_{0};
};

}  // namespace s1_reflexes

int main(int argc, char** argv) {
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<s1_reflexes::ReflexeTranslation>());
  rclcpp::shutdown();
  return 0;
}
