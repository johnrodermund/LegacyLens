package dev.legacylens.guard;

import java.util.List;

/** What {@link Inspector} found in one test method: G4 (asserts), G5 (callsTarget), G6 (bannedApis). */
public record MethodReport(String name, boolean asserts, boolean callsTarget, List<String> bannedApis) {

    public MethodReport {
        bannedApis = List.copyOf(bannedApis);
    }
}
