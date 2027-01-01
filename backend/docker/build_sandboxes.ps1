# Script PowerShell pour construire les 6 images Docker sandbox CodeCheck
$ErrorActionPreference = "Stop"
$DockerDir = Split-Path -Parent $MyInvocation.MyCommand.Path

$Images = @(
    @{ Tag = "codecheck-runner:latest";      File = "Dockerfile.runner"; Label = "Python 3.11" },
    @{ Tag = "codecheck-runner-node:latest"; File = "Dockerfile.node";   Label = "Node.js 20 / JavaScript" },
    @{ Tag = "codecheck-runner-java:latest"; File = "Dockerfile.java";   Label = "Java JDK 21" },
    @{ Tag = "codecheck-runner-php:latest";  File = "Dockerfile.php";    Label = "PHP 8.3 CLI" },
    @{ Tag = "codecheck-runner-dart:latest"; File = "Dockerfile.dart";   Label = "Dart 3 SDK" },
    @{ Tag = "codecheck-runner-rust:latest"; File = "Dockerfile.rust";   Label = "Rust (rustc 2021)" }
)

foreach ($img in $Images) {
    Write-Host "==> Construction de $($img.Tag) ($($img.Label))..." -ForegroundColor Cyan
    docker build -f (Join-Path $DockerDir $img.File) -t $img.Tag $DockerDir
    if ($LASTEXITCODE -ne 0) {
        throw "Echec de la construction de l'image $($img.Tag) (code de sortie $LASTEXITCODE)."
    }
}

Write-Host "Toutes les 6 images sandbox CodeCheck sont pretes !" -ForegroundColor Green
