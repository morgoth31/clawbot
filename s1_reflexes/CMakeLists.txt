cmake_minimum_required(VERSION 3.8)
project(s1_reflexes CXX)

# Décisions pures du système 1, plus un nœud d'observation. Aucune décision de ce paquet ne
# dépend d'une horloge système, d'un nœud ou d'un modèle physique : c'est ce qui permet de
# les tester avant de les brancher.

if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  add_compile_options(-Wall -Wextra -Wpedantic -Werror)
endif()
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(sensor_msgs REQUIRED)
find_package(std_msgs REQUIRED)

add_library(${PROJECT_NAME} INTERFACE)
target_include_directories(${PROJECT_NAME} INTERFACE
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>)
ament_export_include_directories(include)
install(DIRECTORY include/ DESTINATION include)

# Nœud d'observation : publie sa décision, n'écrit jamais sur /cmd_vel_safe.
add_executable(reflex_translation_node src/reflex_translation_node.cpp)
target_link_libraries(reflex_translation_node ${PROJECT_NAME})
ament_target_dependencies(reflex_translation_node rclcpp geometry_msgs sensor_msgs std_msgs)
install(TARGETS reflex_translation_node DESTINATION lib/${PROJECT_NAME})

if(BUILD_TESTING)
  # Chaque banc est un binaire autonome qui rend un code de sortie : CTest enregistre chaque
  # banc comme un test, ce qui laisse colcon compter les échecs sans les diluer.
  add_executable(test_translation test/test_translation.cpp)
  target_link_libraries(test_translation ${PROJECT_NAME})
  add_test(NAME translation COMMAND test_translation)

  # Non-régression sur la vraie carrosserie : neuf trajets, poteau de 6 cm, plus les cas
  # que la règle par secteurs laissait passer (scan vide, invalide, tronqué, périmé).
  add_executable(test_gabarit test/test_gabarit.cpp)
  target_link_libraries(test_gabarit ${PROJECT_NAME})
  add_test(NAME gabarit COMMAND test_gabarit)

  add_executable(test_distance test/test_distance.cpp)
  target_link_libraries(test_distance ${PROJECT_NAME})
  add_test(NAME distance COMMAND test_distance)

  # Le couloir diagonal : écrit avant d'avoir un test, donc couvert maintenant, avant de
  # s'en servir pour piloter.
  add_executable(test_corridor test/test_corridor.cpp)
  target_link_libraries(test_corridor ${PROJECT_NAME})
  add_test(NAME corridor COMMAND test_corridor)

  add_executable(test_rotation test/test_rotation.cpp)
  target_link_libraries(test_rotation ${PROJECT_NAME})
  add_test(NAME rotation COMMAND test_rotation)

  add_executable(test_commands test/test_commands.cpp)
  target_link_libraries(test_commands ${PROJECT_NAME})
  add_test(NAME commands COMMAND test_commands)

  add_executable(test_validite test/test_validite.cpp)
  target_link_libraries(test_validite ${PROJECT_NAME})
  add_test(NAME validite COMMAND test_validite)

  # Le gabarit doit correspondre à la description : un test le vérifie, pour que la règle
  # ne puisse pas de nouveau décrire un autre robot que celui de l'URDF.
  find_package(ament_cmake_pytest REQUIRED)
  ament_add_pytest_test(test_gabarit_urdf test/test_gabarit_urdf.py
    ENV PYTHONPATH=${CMAKE_SOURCE_DIR}/..)
endif()

ament_package()
