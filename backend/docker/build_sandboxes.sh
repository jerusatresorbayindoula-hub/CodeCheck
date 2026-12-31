#!/usr/bin/env bash
set -euo pipefail
DOCKER_DIR="$(cd "$(dirname "$0")" && pwd)"

build_img() {
  echo "==> Construction de $1 ($3)..."
  docker build -f "$DOCKER_DIR/$2" -t "$1" "$DOCKER_DIR"
}

build_img "codecheck-runner:latest"      "Dockerfile.runner" "Python 3.11"
build_img "codecheck-runner-node:latest" "Dockerfile.node"   "Node.js 20 / JavaScript"
build_img "codecheck-runner-java:latest" "Dockerfile.java"   "Java JDK 21"
build_img "codecheck-runner-php:latest"  "Dockerfile.php"    "PHP 8.3 CLI"
build_img "codecheck-runner-dart:latest" "Dockerfile.dart"   "Dart 3 SDK"
build_img "codecheck-runner-rust:latest" "Dockerfile.rust"   "Rust (rustc 2021)"

echo "Toutes les 6 images sandbox CodeCheck sont pretes !"
