#!/bin/sh
# Runs inside one sandbox container. Input: the test source under /in. Output: /out.
# MODE is inspect, prune, merge, test or measure. A compile error is a result (exit 0 without
# compile.ok); a non-zero exit means the sandbox itself failed.
set -eu
: "${MODE:?}" "${TEST_CLASS:?}"
SEEDS="${SEEDS:-1 2 3}"
RUN_LIMIT_S="${RUN_LIMIT_S:-30}"
mkdir -p /work/tmp /work/test-classes /out
export JAVA_TOOL_OPTIONS="-Djava.io.tmpdir=/work/tmp -Duser.home=/work"
# Jars are listed one by one: the JUnit console's --class-path does not expand `dir/*`.
jars() { for j in "$1"/*.jar; do printf ':%s' "$j"; done; }
CP="/work/test-classes:/ofbiz/classes$(jars /ofbiz/lib)$(jars /tools/test-lib)"
# Mockito's inline mock maker is loaded as an agent up front: attaching it at runtime
# needs a writable /tmp, which this read-only container does not have.
MOCK_AGENT="-javaagent:$(ls /tools/test-lib/byte-buddy-agent-*.jar)"
IN_DIR="${IN_DIR:-/in}"
SRC="$IN_DIR/$(echo "$TEST_CLASS" | tr . /).java"
T_START=$(date +%s%N)
T0=$T_START
TIMINGS=""
mark() { now=$(date +%s%N); LAST_MS=$(( (now - T_START) / 1000000 )); TIMINGS="$TIMINGS\"$1\": $LAST_MS,"; T_START=$now; }
finish() { printf '{%s"done": 0}\n' "$TIMINGS" > /out/timings.json; }

case "$MODE" in
  inspect|prune|merge)
    # 69 (EX_UNAVAILABLE) is kept for this case; the runner turns it into a 503.
    if [ ! -f /tools/lens-guard.jar ]; then echo "lens-guard not built" >&2; exit 69; fi
    if [ "$MODE" = inspect ]; then
      # Exit 2 means the source does not parse. Like a compile error, that is a result:
      # the message goes to compile.log and there is no inspect.json.
      rc=0
      java -jar /tools/lens-guard.jar inspect "$SRC" --target "${TARGET:?}" \
          > /out/inspect.json 2> /out/inspect.log || rc=$?
      if [ "$rc" -eq 2 ]; then
        rm -f /out/inspect.json; cp /out/inspect.log /out/compile.log
      elif [ "$rc" -ne 0 ]; then
        cat /out/inspect.log >&2; exit "$rc"
      fi
    elif [ "$MODE" = merge ]; then
      # Exit 2 (a file does not parse) and 64 (nothing to add) are answers for the caller:
      # the message goes to merge.log and there is no merged.java.
      rc=0
      java -jar /tools/lens-guard.jar merge "$SRC" --add /work/add/Extra.java           > /out/merged.java 2> /out/merge.log || rc=$?
      if [ "$rc" -eq 2 ] || [ "$rc" -eq 64 ]; then
        rm -f /out/merged.java
      elif [ "$rc" -ne 0 ]; then
        cat /out/merge.log >&2; exit "$rc"
      fi
    else
      java -jar /tools/lens-guard.jar prune "$SRC" --drop "${DROP:?}" > /out/pruned.java
    fi
    mark "$MODE"; finish; exit 0 ;;
  test|measure) ;;
  *) echo "unknown MODE $MODE" >&2; exit 64 ;;
esac

: "${TARGET:?}"
# javac only requires a public class to match its file name, so a source declaring some
# other class still compiles. Then nothing would run; treat it as a compile failure.
CLASS_FILE="/work/test-classes/$(echo "$TEST_CLASS" | tr . /).class"
if javac -proc:none -nowarn -encoding UTF-8 -d /work/test-classes -cp "$CP" "$SRC" > /out/compile.log 2>&1    && { [ -f "$CLASS_FILE" ] || { echo "error: $SRC does not declare class $TEST_CLASS" >> /out/compile.log; false; }; }; then
  # Every class the file declares lands first on the classpath. One with the name of an OFBiz
  # class would replace it, and the tests would pass against the copy.
  SHADOW=0
  for c in $(cd /work/test-classes && find . -name '*.class'); do
    c=${c#./}
    if [ -e "/ofbiz/classes/$c" ]; then
      echo "error: the file declares $c, which would replace OFBiz's own class" >> /out/compile.log
      SHADOW=1
    fi
  done
fi
if [ -f "$CLASS_FILE" ] && [ "${SHADOW:-1}" = 0 ]; then
  touch /out/compile.ok
else
  mark compile; finish; exit 0
fi
mark compile

# A test run normally takes 1 to 2 s. One that hangs is killed by itself, so it costs its own
# run and not the others. How long the compile just took says how slow this machine is now:
# a run gets 10 times that if it is more, so a busy machine does not look like a hang.
if [ $((LAST_MS / 100)) -gt "$RUN_LIMIT_S" ]; then RUN_LIMIT_S=$((LAST_MS / 100)); fi
# But every run must fit in the time left, or a hang would end as a timeout and not a verdict.
N_RUNS=$(echo $SEEDS | wc -w)
LEFT_MS=$(( ${LENS_TIMEOUT_S:-120} * 1000 - ($(date +%s%N) - T0) / 1000000 - 10000 ))
FITS_S=$(( LEFT_MS / N_RUNS / 1000 ))
if [ "$FITS_S" -lt "$RUN_LIMIT_S" ]; then RUN_LIMIT_S=$(( FITS_S > 1 ? FITS_S : 1 )); fi

# One fresh JVM per seed, each with its own random method order. A failing test makes
# the launcher exit 1, which is a result, so its exit code is ignored here.
FIRST=1
for seed in $SEEDS; do
  AGENT=""
  if [ "$MODE" = measure ] && [ "$FIRST" = 1 ]; then
    AGENT="-javaagent:/tools/jacoco/jacocoagent.jar=destfile=/work/jacoco.exec,includes=${TARGET}*"
  fi
  # --foreground keeps the JVM in this process group, which the overall limit kills as a whole.
  timeout --foreground -s KILL "$RUN_LIMIT_S" \
      java $MOCK_AGENT $AGENT -jar /tools/test-lib/junit-platform-console-standalone-*.jar execute \
      --class-path "$CP" --select-class "$TEST_CLASS" --reports-dir "/out/junit-$seed" \
      --disable-banner --details=none \
      --config 'junit.jupiter.testmethod.order.default=org.junit.jupiter.api.MethodOrderer$Random' \
      --config "junit.jupiter.execution.order.random.seed=$seed" > "/out/junit-$seed.log" 2>&1 || true
  mark "run_$seed"
  FIRST=0
done
[ "$MODE" = test ] && { finish; exit 0; }

# Coverage of the target class and its nested classes only.
PKG_DIR="/ofbiz/classes/$(echo "${TARGET%.*}" | tr . /)"
SIMPLE="${TARGET##*.}"
mkdir -p /work/target-classes
cp "$PKG_DIR/$SIMPLE.class" /work/target-classes/
find "$PKG_DIR" -maxdepth 1 -name "$SIMPLE\$*.class" -exec cp {} /work/target-classes/ \;
if [ -f /work/jacoco.exec ]; then
  java -jar /tools/jacoco/jacococli.jar report /work/jacoco.exec \
      --classfiles /work/target-classes --xml /out/jacoco.xml > /out/jacoco.log 2>&1
fi
mark jacoco

java -cp "$(jars /tools/pit | cut -c2-):$CP" org.pitest.mutationtest.commandline.MutationCoverageReport \
    --reportDir /out/pit --targetClasses "$TARGET,$TARGET\$*" --targetTests "$TEST_CLASS" \
    --sourceDirs "$IN_DIR" --outputFormats XML --mutators DEFAULTS --threads 2 \
    --timestampedReports=false --jvmArgs="$MOCK_AGENT" > /out/pit.log 2>&1 || echo "pit failed" >> /out/pit.log
mark pit
finish
