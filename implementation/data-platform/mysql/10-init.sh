#!/bin/bash
# Sourced by the official MySQL entrypoint on an empty data directory.
(
  set -eu
  cpw_app_pass=$(cat /run/secrets/cpw_app_password)
  cpw_hive_pass=$(cat /run/secrets/cpw_hive_password)
  [[ "$cpw_app_pass" =~ ^[0-9a-f]{48}$ && "$cpw_hive_pass" =~ ^[0-9a-f]{48}$ ]]
  MYSQL_PWD="$(cat /run/secrets/cpw_root_password)" mysql --protocol=socket --user=root --default-character-set=utf8mb4 <<SQL
CREATE DATABASE cpw_app CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_ai_ci;
CREATE DATABASE hive_metastore CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
CREATE USER 'cpw_app_user'@'%' IDENTIFIED BY '$cpw_app_pass';
CREATE USER 'hive_meta'@'%' IDENTIFIED BY '$cpw_hive_pass';
GRANT ALL PRIVILEGES ON \`cpw\_app\`.* TO 'cpw_app_user'@'%';
GRANT ALL PRIVILEGES ON \`hive\_metastore\`.* TO 'hive_meta'@'%';
SQL
)
