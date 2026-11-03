# The sandbox: JDK 17 plus the test tools, nothing else. The runner starts one container
# per request from this image, with no network and OFBiz mounted read-only.
FROM eclipse-temurin:17.0.20_8-jdk-noble AS tools

COPY versions.env /versions.env
# Each jar is checked against the .sha1 file Maven Central publishes next to it.
RUN set -eu; . /versions.env; \
    apt-get update -q && apt-get install -yq --no-install-recommends curl ca-certificates >/dev/null; \
    M=https://repo1.maven.org/maven2; \
    get() { dir="$1"; path="$2"; name="$(basename "$path")"; mkdir -p "$dir"; \
            curl -fsSL "$M/$path" -o "$dir/$name"; \
            echo "$(curl -fsSL "$M/$path.sha1" | cut -c1-40)  $dir/$name" | sha1sum -c -; }; \
    get /tools/test-lib org/junit/platform/junit-platform-console-standalone/$JUNIT_CONSOLE_VERSION/junit-platform-console-standalone-$JUNIT_CONSOLE_VERSION.jar; \
    get /tools/test-lib org/mockito/mockito-core/$MOCKITO_VERSION/mockito-core-$MOCKITO_VERSION.jar; \
    get /tools/test-lib net/bytebuddy/byte-buddy/$BYTE_BUDDY_VERSION/byte-buddy-$BYTE_BUDDY_VERSION.jar; \
    get /tools/test-lib net/bytebuddy/byte-buddy-agent/$BYTE_BUDDY_VERSION/byte-buddy-agent-$BYTE_BUDDY_VERSION.jar; \
    get /tools/test-lib org/objenesis/objenesis/$OBJENESIS_VERSION/objenesis-$OBJENESIS_VERSION.jar; \
    get /tools/test-lib org/hamcrest/hamcrest/$HAMCREST_VERSION/hamcrest-$HAMCREST_VERSION.jar; \
    get /tools/jacoco org/jacoco/org.jacoco.agent/$JACOCO_VERSION/org.jacoco.agent-$JACOCO_VERSION-runtime.jar; \
    get /tools/jacoco org/jacoco/org.jacoco.cli/$JACOCO_VERSION/org.jacoco.cli-$JACOCO_VERSION-nodeps.jar; \
    get /tools/pit org/pitest/pitest/$PITEST_VERSION/pitest-$PITEST_VERSION.jar; \
    get /tools/pit org/pitest/pitest-entry/$PITEST_VERSION/pitest-entry-$PITEST_VERSION.jar; \
    get /tools/pit org/pitest/pitest-command-line/$PITEST_VERSION/pitest-command-line-$PITEST_VERSION.jar; \
    get /tools/pit org/pitest/pitest-junit5-plugin/$PITEST_JUNIT5_VERSION/pitest-junit5-plugin-$PITEST_JUNIT5_VERSION.jar; \
    mv /tools/jacoco/org.jacoco.agent-*-runtime.jar /tools/jacoco/jacocoagent.jar; \
    mv /tools/jacoco/org.jacoco.cli-*-nodeps.jar /tools/jacoco/jacococli.jar

# lens-guard comes from the `lens-guard` build context (compose sets it; by hand:
# `docker build --build-context lens-guard=lens-guard docker/sandbox`). Its tests run here.
FROM maven:3.9.16-eclipse-temurin-17 AS guard
WORKDIR /build
COPY --from=lens-guard pom.xml ./
COPY --from=lens-guard src ./src
RUN --mount=type=cache,target=/root/.m2 mvn -q -B package

FROM eclipse-temurin:17.0.20_8-jdk-noble
COPY --from=tools /tools /tools
COPY --from=guard /build/target/lens-guard.jar /tools/lens-guard.jar
COPY run.sh job.sh /
RUN chmod 0555 /run.sh /job.sh && useradd --uid 10001 --no-create-home --home-dir /work sandbox
USER 10001:10001
ENTRYPOINT ["/bin/sh", "/run.sh"]
