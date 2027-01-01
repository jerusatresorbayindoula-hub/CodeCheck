# Image sandbox CodeCheck Dart 3 SDK
FROM dart:stable

RUN useradd -m -u 1000 runner \
    && mkdir -p /opt/codecheck

COPY probe.dart /opt/codecheck/probe.dart
RUN chmod 555 /opt/codecheck/probe.dart

WORKDIR /workspace
USER 1000:1000
