# Image sandbox CodeCheck Java (JDK 21 + compilation javac isolee dans /tmp)
FROM eclipse-temurin:21-jdk-alpine

RUN adduser -D -u 1000 runner \
    && mkdir -p /opt/codecheck

COPY Probe.java /opt/codecheck/Probe.java
RUN javac /opt/codecheck/Probe.java -d /opt/codecheck \
    && chmod 555 /opt/codecheck/Probe.java /opt/codecheck/Probe.class

WORKDIR /workspace
USER 1000:1000
