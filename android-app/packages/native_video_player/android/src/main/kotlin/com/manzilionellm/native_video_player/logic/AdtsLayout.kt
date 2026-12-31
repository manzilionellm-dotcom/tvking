package com.manzilionellm.native_video_player.logic

/**
 * Lit l'en-tête que le démultiplexeur a déjà reconnu. On ne cherche jamais
 * un motif de synchronisation dans les octets audio. Le tampon d'entrée est
 * emprunté pour la durée d'un seul consume, les blocs TS peuvent couper
 * l'en-tête à n'importe quel octet, y compris au milieu du CRC.
 */
internal class AdtsLayout {
    private val tail = ByteArray(9)
    private var retained = 0
    private var input: ByteArray? = null
    private var from = 0
    private var until = 0
    private var rate = 0
    private var channels = 0
    private var length = 0

    fun begin(data: ByteArray, start: Int, limit: Int) {
        input = data
        from = start
        until = limit
    }

    private fun octet(i: Int): Int {
        val b = if (i < from) tail[retained + i - from] else input!![i]
        return b.toInt() and 255
    }

    fun payload(position: Int) {
        channels = 0
        if (input == null || position !in from..until) return
        val available = position - from + retained
        for (header in 7..9 step 2) {
            if (available < header) break
            val i = position - header
            if (octet(i) != 255) continue
            val sync = octet(i + 1)
            if (sync and 0xf6 != 0xf0 || (sync and 1 == 1) != (header == 7)) continue
            val a = octet(i + 2)
            val b = octet(i + 3)
            val index = (a ushr 2) and 15
            // AAC LC, un seul bloc brut. Le programme PCE et les autres
            // configurations restent entièrement du ressort de Media3.
            if (a ushr 6 != 1 || index !in rates.indices || octet(i + 6) and 3 != 0) continue
            val count = ((a and 1) shl 2) or (b ushr 6)
            if (count != 2 && count != 6) continue
            val size = ((b and 3) shl 11) or (octet(i + 4) shl 3) or (octet(i + 5) ushr 5)
            if (size <= header) continue
            channels = count
            rate = rates[index]
            length = size - header
            return
        }
    }

    fun end() {
        val data = input ?: return
        val n = minOf(until - from, tail.size)
        val keep = minOf(retained, tail.size - n)
        if (keep > 0) tail.copyInto(tail, 0, retained - keep, retained)
        data.copyInto(tail, keep, until - n, until)
        retained = n + keep
        input = null
    }

    fun finish(size: Int, sampleRate: Int): Int {
        val count = if (size == length && sampleRate == rate) channels else 0
        channels = 0
        return count
    }

    fun reset() {
        retained = 0
        channels = 0
        input = null
    }

    private companion object {
        val rates = intArrayOf(96000, 88200, 64000, 48000, 44100, 32000, 24000, 22050, 16000, 12000, 11025, 8000, 7350)
    }
}
