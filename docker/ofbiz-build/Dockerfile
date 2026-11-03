# Builds OFBiz once at the commit in ofbiz.lock and exports it as a read-only volume:
#   /ofbiz/classes  compiled main classes and resources of every component
#   /ofbiz/lib      runtime jars, minus the test libraries the sandbox brings itself
#   /ofbiz/src      the source tree, for indexing
#   /ofbiz/COMMIT   the full commit SHA
FROM gradle:9.8.2-jdk17 AS build

ARG OFBIZ_COMMIT
RUN test -n "$OFBIZ_COMMIT"
WORKDIR /src
RUN git init -q . \
    && git remote add origin https://github.com/apache/ofbiz-framework.git \
    && git fetch -q --depth 1 origin "$OFBIZ_COMMIT" \
    && git checkout -q FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$OFBIZ_COMMIT"

COPY export-classpath.gradle /export-classpath.gradle
RUN gradle --no-daemon --init-script /export-classpath.gradle \
        -Plegacylens.out=/export/alllib classes exportLegacyLens

# OFBiz's main classpath carries JUnit 6 API jars. The sandbox brings its own JUnit,
# Mockito and Hamcrest matched to PIT's JUnit 5 plugin, so these are removed and listed.
RUN mkdir -p /export/lib /export/classes \
    && cd /export/alllib \
    && ls | grep -E '^(junit-|opentest4j-|apiguardian-|hamcrest-)' > /export/excluded-jars.txt || true \
    && ls | grep -vE '^(junit-|opentest4j-|apiguardian-|hamcrest-)' | xargs -I{} mv {} /export/lib/ \
    && rm -rf /export/alllib \
    && for d in /src/build/classes/*/main /src/build/resources/main; do cp -r "$d"/. /export/classes/; done \
    && rm -rf /src/.git /src/build /src/.gradle \
    && cp -r /src /export/src \
    && echo "$OFBIZ_COMMIT" > /export/COMMIT

FROM alpine:3.20.3
COPY --from=build /export /export
COPY entrypoint.sh /entrypoint.sh
ENTRYPOINT ["/bin/sh", "/entrypoint.sh"]
