import com.manzilionellm.native_video_player.logic.AdtsLayout
import kotlin.test.Test
import kotlin.test.assertEquals

class AdtsLayoutTest {
    // profile = audioObjectType - 1. La longueur ADTS inclut l’en-tête et le CRC éventuel.
    private fun header(
        channels: Int,
        size: Int = 319,
        crc: Boolean = false,
        rateIndex: Int = 3,
        profile: Int = 1,
    ): ByteArray {
        val length = size + if (crc) 9 else 7
        val base = byteArrayOf(
            0xff.toByte(),
            (if (crc) 0xf0 else 0xf1).toByte(),
            ((profile shl 6) or (rateIndex shl 2) or (channels shr 2)).toByte(),
            (((channels and 3) shl 6) or (length shr 11)).toByte(),
            (length shr 3).toByte(),
            (((length and 7) shl 5) or 0x1f).toByte(),
            0xfc.toByte(),
        )
        // Ces deux octets ne servent qu’à tester la position du premier octet utile.
        return if (crc) base + byteArrayOf(0x12, 0x34) else base
    }

    private fun read(
        h: ByteArray,
        size: Int = 319,
        rate: Int = 48_000,
        parser: AdtsLayout = AdtsLayout(),
    ): Int {
        val data = h + ByteArray(size.coerceIn(1, 8192))
        parser.begin(data, 0, data.size)
        parser.payload(h.size)
        val result = parser.finish(size, rate)
        parser.end()
        return result
    }

    @Test
    fun deuxEntetesReelsAutourDuChangementDeLaMireA16Secondes() {
        // Dernière trame stéréo puis première trame 5.1 sur le même PID.
        val before = byteArrayOf(-1, -15, 0x4c, -128, 0x2a, 0x1f, -4)
        val after = byteArrayOf(-1, -15, 0x4d, -128, -128, 0x3f, -4)
        val parser = AdtsLayout()
        assertEquals(2, read(before, size = 329, parser = parser))
        assertEquals(6, read(after, size = 1018, parser = parser))
        assertEquals(2, read(before, size = 329, parser = parser))
    }

    @Test
    fun toutesLesCoupuresDesEntetesDeSeptEtNeufOctets() {
        for (crc in listOf(false, true)) {
            for (channels in listOf(2, 6)) {
                val h = header(channels, crc = crc)
                for (cut in 1..h.size) {
                    val parser = AdtsLayout()
                    val a = ByteArray(15) + h.copyOfRange(0, cut) + ByteArray(13)
                    parser.begin(a, 4, 15 + cut)
                    parser.end()
                    // La fin du tampon précédent et le préfixe du suivant sont hors bloc.
                    val b = ByteArray(12) + h.copyOfRange(cut, h.size) + ByteArray(319)
                    parser.begin(b, 12, b.size)
                    parser.payload(12 + h.size - cut)
                    assertEquals(channels, parser.finish(319, 48_000), "crc=$crc, coupure=$cut")
                    parser.end()
                }
            }
        }
    }

    @Test
    fun historiqueDesNeufOctetsAvecTamponReutilisePuisChargeEnTroisBlocs() {
        val parser = AdtsLayout()
        val reused = ByteArray(17)
        for (octet in header(6, crc = true)) {
            reused[5] = octet
            parser.begin(reused, 5, 6)
            parser.end()
            reused.fill(0)
        }
        parser.begin(reused, 8, 11)
        parser.payload(8)
        parser.end()
        parser.begin(ByteArray(300), 0, 300)
        parser.end()
        parser.begin(reused, 0, 16)
        assertEquals(6, parser.finish(319, 48_000))
        parser.end()
    }

    @Test
    fun changementDansLesDeuxSensAuSeinDuMemeBloc() {
        val parser = AdtsLayout()
        val channels = listOf(6, 2, 6, 6, 2)
        val headers = channels.mapIndexed { i, ch -> header(ch, crc = i % 2 == 1) }
        val block = headers.fold(ByteArray(11)) { acc, h -> acc + h + ByteArray(319) }
        parser.begin(block, 11, block.size)
        var pos = 11
        headers.forEachIndexed { i, h ->
            pos += h.size
            parser.payload(pos)
            assertEquals(channels[i], parser.finish(319, 48_000), "trame $i")
            pos += 319
        }
        parser.end()
    }

    @Test
    fun fauxEnteteHorsDebutDeBlocEtSyncNonAdjacentIgnores() {
        val parser = AdtsLayout()
        val data = header(6) + ByteArray(319)
        parser.begin(data, 7, data.size)
        parser.payload(7)
        assertEquals(0, parser.finish(319, 48_000))
        parser.end()
        assertEquals(0, read(header(2) + byteArrayOf(0)))
        assertEquals(0, read(header(6, crc = true).copyOf(7)))
        assertEquals(0, read(header(2) + byteArrayOf(0x12, 0x34)))
    }

    @Test
    fun tailleUtileExacteSansEnteteNiCrcEtLongueurSurTreizeBits() {
        for (crc in listOf(false, true)) {
            val overhead = if (crc) 9 else 7
            val h = header(6, crc = crc)
            for (wrong in listOf(-1, 0, 318, 320, 319 + overhead)) {
                assertEquals(0, read(h, size = wrong), "crc=$crc, taille=$wrong")
            }
            val max = 8191 - overhead
            assertEquals(6, read(header(6, size = max, crc = crc), size = max))
            assertEquals(0, read(header(6, size = 0, crc = crc), size = 0))
        }
    }

    @Test
    fun indexDeFrequenceConcordantEtValeursReservees() {
        val rates = listOf(96_000, 88_200, 64_000, 48_000, 44_100, 32_000, 24_000,
            22_050, 16_000, 12_000, 11_025, 8_000, 7_350)
        for ((index, rate) in rates.withIndex()) {
            val h = header(2, rateIndex = index)
            assertEquals(2, read(h, rate = rate))
            assertEquals(0, read(h, rate = rate + 1))
        }
        for (index in 13..15) assertEquals(0, read(header(6, rateIndex = index)))
        assertEquals(0, read(header(2), rate = 0))
    }

    @Test
    fun autresProfilsConfigurationsEtMotsDeSynchronisationInvalides() {
        for (profile in listOf(0, 2, 3)) assertEquals(0, read(header(2, profile = profile)))
        for (channels in listOf(0, 1, 3, 4, 5, 7)) assertEquals(0, read(header(channels)))
        assertEquals(0, read(header(6).also { it[0] = 0x7f }))
        assertEquals(0, read(header(6).also { it[1] = 0xe1.toByte() }))
        assertEquals(0, read(header(6).also { it[1] = 0xf3.toByte() })) // layer non nul
        for (blocks in 1..3) {
            assertEquals(0, read(header(6).also { it[6] = (0xfc or blocks).toByte() }))
        }
    }

    @Test
    fun unPayloadInvalideNeReutilisePasLeFormatPrecedent() {
        val parser = AdtsLayout()
        val h = header(6)
        val data = ByteArray(5) + h + ByteArray(319)
        parser.begin(data, 5, data.size)
        parser.payload(5 + h.size)
        assertEquals(6, parser.finish(319, 48_000))
        parser.payload(4)
        assertEquals(0, parser.finish(319, 48_000))
        parser.payload(data.size + 1)
        assertEquals(0, parser.finish(319, 48_000))
        parser.end()
        assertEquals(2, read(header(2), parser = parser))
    }

    @Test
    fun entetePartageEntreDeuxTramesDansLeMemeTamponReutilise() {
        val parser = AdtsLayout()
        val first = header(2, size = 23)
        val next = header(6, size = 111, crc = true)
        val data = ByteArray(188)
        first.copyInto(data, 10)
        val offset = 10 + first.size + 23
        next.copyInto(data, offset, 0, 8)
        parser.begin(data, 10, offset + 8)
        parser.payload(10 + first.size)
        assertEquals(2, parser.finish(23, 48_000))
        parser.end()
        data.fill(0)
        data[4] = next.last()
        parser.begin(data, 4, 5 + 111)
        parser.payload(5)
        assertEquals(6, parser.finish(111, 48_000))
        parser.end()
    }

    @Test
    fun finishConsommeLaTrameMemeSiSaTailleEtaitInvalide() {
        val parser = AdtsLayout()
        assertEquals(2, read(header(2), parser = parser))
        assertEquals(0, parser.finish(319, 48_000))
        assertEquals(0, read(header(6), size = 318, parser = parser))
        assertEquals(0, parser.finish(319, 48_000))
        assertEquals(6, read(header(6), parser = parser))
    }

    @Test
    fun seekEffaceLEnteteEnAttenteEtLaTrameCommencee() {
        val parser = AdtsLayout()
        val h = header(6, crc = true)
        parser.begin(h, 0, h.size)
        parser.end()
        parser.reset()
        parser.begin(ByteArray(319), 0, 319)
        parser.payload(0)
        assertEquals(0, parser.finish(319, 48_000))
        parser.end()

        parser.begin(h + ByteArray(5), 0, h.size + 5)
        parser.payload(h.size)
        parser.end()
        parser.reset()
        assertEquals(0, parser.finish(319, 48_000))
        assertEquals(2, read(header(2), parser = parser))
    }
}
