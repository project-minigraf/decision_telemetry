#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd "$(dirname "$0")" && pwd)"
project_root="$(cd "$script_dir/../.." && pwd)"
if [[ $# -ne 1 ]]; then echo "Usage: $0 <output_dir>" >&2; exit 1; fi
output_dir="$1"
tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT
runtime_jar="$project_root/java/trail-runtime/target/trail-runtime-0.1.0-SNAPSHOT.jar"
plugin_jar="$project_root/java/trail-javac/target/trail-javac-0.1.0-SNAPSHOT.jar"
mvn -N -q -f "$project_root/java/pom.xml" dependency:copy \
  -Dartifact=commons-codec:commons-codec:1.17.1:jar \
  -DoutputDirectory="$tmp_dir"
mvn -N -q -f "$project_root/java/pom.xml" dependency:copy \
  -Dartifact=commons-codec:commons-codec:1.17.1:jar:sources \
  -DoutputDirectory="$tmp_dir"
codec_jar="$tmp_dir/commons-codec-1.17.1.jar"
src_jar="$tmp_dir/commons-codec-1.17.1-sources.jar"
mkdir "$tmp_dir/src"
unzip -p "$src_jar" org/apache/commons/codec/binary/BinaryCodec.java \
  > "$tmp_dir/src/BinaryCodec.java"
mkdir "$tmp_dir/classes"
javac -processorpath "$plugin_jar:$runtime_jar" \
  -Xplugin:"DecisionTelemetry packages=org.apache.commons.codec.binary" \
  -cp "$runtime_jar:$codec_jar" -d "$tmp_dir/classes" \
  "$tmp_dir/src/BinaryCodec.java"
cat > "$tmp_dir/Probe.java" <<'EOF'
import io.github.adityamukho.trail.Decisions;
import org.apache.commons.codec.binary.BinaryCodec;
import java.time.Duration;
public class Probe {
  public static void main(String[] args) throws Exception {
    byte[] decoded = BinaryCodec.fromAscii(args[0].toCharArray());
    if (decoded.length != 1) throw new RuntimeException("wrong length");
    if (decoded[0] != Byte.parseByte(args[1])) throw new RuntimeException("wrong value");
    if (!Decisions.flush(Duration.ofSeconds(30))) throw new IllegalStateException("Failed to flush decisions");
  }
}
EOF
javac -cp "$runtime_jar:$codec_jar" -d "$tmp_dir/classes" "$tmp_dir/Probe.java"
mvn -q -f "$project_root/java/trail-demo/pom.xml" dependency:build-classpath \
  -Dmdep.outputFile="$tmp_dir/deps.txt"
deps="$(cat "$tmp_dir/deps.txt")"
shopt -s nullglob
for entry in "00000000 0" "00000001 1"; do
  read -r hex expected <<< "$entry"
  run_dir="$tmp_dir/run-$hex"
  mkdir "$run_dir"
  java -cp "$tmp_dir/classes:$runtime_jar:$codec_jar:$deps" \
    -Dtrail.sample=1 -Dtrail.sink=minigraf -Dtrail.dir="$run_dir" \
    Probe "$hex" "$expected"
  graphs=("$run_dir"/*.graph)
  if [[ ${#graphs[@]} -ne 1 ]]; then
    echo "Expected 1 graph, got ${#graphs[@]}" >&2
    exit 1
  fi
done
mkdir "$output_dir"
cp "$tmp_dir/run-00000000"/*.graph "$output_dir/zero.graph"
cp "$tmp_dir/run-00000001"/*.graph "$output_dir/one.graph"
echo "success"
