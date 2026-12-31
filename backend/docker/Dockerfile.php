# Image sandbox CodeCheck PHP 8.3 CLI
FROM php:8.3-cli-alpine

RUN adduser -D -u 1000 runner \
    && mkdir -p /opt/codecheck

COPY probe.php /opt/codecheck/probe.php
RUN chmod 555 /opt/codecheck/probe.php

WORKDIR /workspace
USER 1000:1000
