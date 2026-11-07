package com.kylin.audio;

import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** Native smoke test: requires KYLINAUDIO_LIB, otherwise skipped (never a green no-op). */
class KylinAudioSmokeTest {

    @BeforeAll
    static void requireNativeCore() {
        Assumptions.assumeTrue(System.getenv("KYLINAUDIO_LIB") != null,
                "KYLINAUDIO_LIB is not set; native smoke test skipped");
    }

    @Test
    void capabilitiesAdvertiseTheShippedCore() {
        String capabilities = KylinAudio.capabilities();
        assertNotNull(capabilities);
        assertTrue(capabilities.contains("\"vad\""), capabilities);
        assertTrue(capabilities.contains("\"asr\""), capabilities);
        assertTrue(capabilities.contains("\"tts\""), capabilities);
    }

    @Test
    void probeTtsIsAvailableAndUnknownCapabilityIsMinusTwo() {
        assertEquals(0, KylinAudio.probe("tts"));
        assertEquals(-2, KylinAudio.probe("no-such-capability"));
    }

    @Test
    void unknownCapabilityCreateFailsWithANonEmptyError() {
        IllegalStateException error = org.junit.jupiter.api.Assertions.assertThrows(
                IllegalStateException.class, () -> KylinAudio.Handle.create("nope", null));
        assertTrue(error.getMessage().contains("failed"));
        assertNotNull(KylinAudio.lastError());
    }
}
