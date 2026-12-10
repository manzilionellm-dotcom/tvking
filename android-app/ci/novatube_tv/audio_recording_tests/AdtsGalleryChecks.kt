package com.example.tv_king.novatube

import java.io.File
import java.nio.ByteBuffer

/** Tests JVM sur un flux ADTS généré par FFmpeg et sa référence MP4. */
fun main(args: Array<String>) {
    val source = File(args[0]).readBytes()
    val buffer = ByteBuffer.wrap(source)
    val frames = checkNotNull(GalleryExportPolicy.adtsFrames(buffer, source.size))
    check(frames.size > 3)
    val first = frames.first()
    val one = ByteBuffer.wrap(source.copyOfRange(0, first.offset + first.size))
    check(GalleryExportPolicy.adtsFrames(one, one.limit()) == listOf(first))
    val rate = args[2].toInt()
    val reference = File(args[1]).readLines().filter { it.isNotBlank() }
    check(frames.size == reference.size)
    val digest = java.security.MessageDigest.getInstance("SHA-256")
    for ((i, frame) in frames.withIndex()) {
        check(frame.timeOffsetUs == 1024_000_000L * i / rate)
        digest.update(source, frame.offset, frame.size)
        val actual = digest.digest().joinToString("") { "%02x".format(it) }
        check(actual == reference[i]) { "unité AAC $i différente de la référence MP4" }
    }
    check(GalleryExportPolicy.adtsFrames(buffer, source.size - 1) == null)
    val unsupported = source.copyOf().apply { this[6] = (this[6].toInt() or 1).toByte() }
    check(GalleryExportPolicy.adtsFrames(ByteBuffer.wrap(unsupported), unsupported.size) == null)
    check(!GalleryExportPolicy.adtsSync(ByteBuffer.wrap(byteArrayOf(0x21, 0x10)), 0, 2))
    // Copie d'une trame avec protection CRC et longueur corrigée. Le CRC ne
    // fait pas partie du payload à copier dans le MP4.
    val crc = source.copyOf(first.offset + first.size + 2)
    System.arraycopy(source, 7, crc, 9, first.size)
    crc[1] = (crc[1].toInt() and 0xfe).toByte()
    crc[3] = ((crc[3].toInt() and 0xfc) or (crc.size ushr 11)).toByte()
    crc[4] = (crc.size ushr 3).toByte()
    crc[5] = ((crc[5].toInt() and 0x1f) or ((crc.size and 7) shl 5)).toByte()
    check(GalleryExportPolicy.adtsFrames(ByteBuffer.wrap(crc), crc.size) ==
            listOf(GalleryExportPolicy.AdtsFrame(9, first.size, 0)))
    println("${frames.size} unités AAC identiques, ${rate} Hz, CRC et PTS vérifiés")
}
