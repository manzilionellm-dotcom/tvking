package com.manzilionellm.native_video_player;

/** Test JVM autonome, sans appareil Android ni connexion à une chaîne. */
public final class LiveBitrateReserveTest {
    private static final int AUTO = Integer.MAX_VALUE;
    private static final int HIGH = 5_000_000;
    private static final int MEDIUM = 2_000_000;
    private static final int LOW = 900_000;
    private final LiveBitrateReserve reserve = new LiveBitrateReserve();
    private int checks;

    private void expect(int expected, int actual) {
        checks++;
        if (actual != expected) {
            throw new AssertionError("Mesure " + checks + " attendue " + expected + ", reçue " + actual);
        }
    }

    private void verify() {
        // Débit faible avec assez de réserve, puis trois baisses consécutives.
        for (int i = 0; i < 30; i++) {
            expect(AUTO, reserve.sample(9_000, LOW, 50, HIGH, MEDIUM, false));
        }
        expect(AUTO, reserve.sample(4_100, LOW, 50, HIGH, MEDIUM, false));
        expect(AUTO, reserve.sample(3_600, LOW, 50, HIGH, MEDIUM, false));
        expect(MEDIUM, reserve.sample(3_100, LOW, 50, HIGH, MEDIUM, false));
        for (int i = 1; i < 60; i++) {
            expect(MEDIUM, reserve.sample(8_000, HIGH, 50, MEDIUM, LOW, false));
        }
        expect(AUTO, reserve.sample(8_000, HIGH, 50, MEDIUM, LOW, false));

        // Mesure trop ancienne, absente ou suffisante, et pause au milieu d'une baisse.
        for (int i = 0; i < 6; i++) {
            expect(AUTO, reserve.sample(4_100 - 500 * i, LOW, 8_000, HIGH, MEDIUM, false));
        }
        for (int i = 0; i < 6; i++) {
            expect(AUTO, reserve.sample(4_100 - 500 * i, 0, 0, HIGH, MEDIUM, false));
        }
        for (int i = 0; i < 6; i++) {
            expect(AUTO, reserve.sample(4_100 - 500 * i, 7_000_000, 20, HIGH, MEDIUM, false));
        }
        expect(AUTO, reserve.sample(1_100, LOW, 50, HIGH, MEDIUM, false));
        expect(AUTO, reserve.sample(600, LOW, 50, HIGH, MEDIUM, false));
        reserve.pause();
        expect(AUTO, reserve.sample(100, LOW, 50, HIGH, MEDIUM, false));

        // Flux unique ou débit inférieur inconnu. Même un arrêt ne le bloque pas.
        for (int i = 0; i < 5; i++) {
            expect(AUTO, reserve.sample(0, 0, -1, HIGH, -1, true));
        }
        reserve.pause();
        // Une seule baisse pendant une interruption continue, puis nouvelle tentative
        // après une minute, y compris si le direct n'offre jamais 6 s de réserve.
        expect(AUTO, reserve.sample(0, 0, -1, HIGH, MEDIUM, true));
        expect(AUTO, reserve.sample(0, 0, -1, HIGH, MEDIUM, true));
        expect(MEDIUM, reserve.sample(0, 0, -1, HIGH, MEDIUM, true));
        for (int i = 0; i < 5; i++) {
            expect(MEDIUM, reserve.sample(0, 0, -1, MEDIUM, LOW, true));
        }
        for (int i = 1; i < 120; i++) {
            expect(MEDIUM, reserve.sample(2_100, 0, -1, MEDIUM, LOW, false));
        }
        expect(AUTO, reserve.sample(2_100, 0, -1, MEDIUM, LOW, false));

        // Retirer seulement notre plafond. Une limite choisie ailleurs est prioritaire.
        for (int i = 0; i < 3; i++) reserve.sample(0, 0, -1, HIGH, MEDIUM, true);
        expect(MEDIUM, reserve.limit());
        expect(LOW, reserve.reset(LOW));
        expect(AUTO, reserve.limit());
        for (int i = 0; i < 3; i++) reserve.sample(0, 0, -1, HIGH, MEDIUM, true);
        expect(AUTO, reserve.reset(MEDIUM));
        expect(AUTO, reserve.limit());
    }

    public static void main(String[] args) {
        LiveBitrateReserveTest test = new LiveBitrateReserveTest();
        test.verify();
        System.out.println("Débit du direct ZUNO, " + test.checks + " vérifications réussies.");
    }
}
