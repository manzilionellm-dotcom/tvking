package com.manzilionellm.native_video_player;

/**
 * Garde-fou du direct adaptatif. Le lecteur garde le choix de la piste.
 * Un échantillon toutes les 500 ms, sans requête réseau supplémentaire.
 */
final class LiveBitrateReserve {
    static final int AUTO = Integer.MAX_VALUE;
    private int limit = AUTO;
    private int risk;
    private int stable;
    private int bufferingSamples;
    private long previous = -1;

    int limit() {
        return limit;
    }

    // Une pause interrompt la série de mesures, sans faire remonter le débit.
    void pause() {
        risk = stable = bufferingSamples = 0;
        previous = -1;
    }

    // Respecter un éventuel plafond extérieur, même au changement de chaîne.
    int reset(int currentMax) {
        int restored = currentMax == limit ? AUTO : currentMax;
        pause();
        limit = AUTO;
        return restored;
    }

    int sample(long bufferMs, long bandwidth, long ageMs, int playing, int lower,
               boolean buffering) {
        boolean fresh = ageMs >= 0 && ageMs < 8_000 && bandwidth > 0;
        boolean falling = previous >= 0 && bufferMs < previous;
        previous = bufferMs;
        bufferingSamples = buffering ? bufferingSamples + 1 : 0;
        boolean weak = fresh && bandwidth < playing * 1.15;
        risk = bufferMs < 4_500 && falling && weak ? risk + 1 : 0;

        // Ne pas descendre plusieurs paliers pour une même interruption.
        if (bufferingSamples == 3 || (!buffering && risk >= 3)) {
            if (lower > 0 && lower < playing) limit = Math.min(limit, lower);
            stable = risk = 0;
        } else if (limit != AUTO) {
            // Après 30 s saines, ou 60 s pour les directs à réserve courte,
            // rendre la main à Media3 sans imposer la piste supérieure.
            stable = !buffering && bufferMs > 1_200 ? stable + 1 : 0;
            if (stable >= 120 ||
                    (stable >= 60 && bufferMs >= 6_000 && fresh && bandwidth > limit * 1.6)) {
                limit = AUTO;
                stable = 0;
            }
        }
        return limit;
    }
}
