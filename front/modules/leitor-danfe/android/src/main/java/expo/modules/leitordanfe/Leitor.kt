package expo.modules.leitordanfe

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.media.ExifInterface
import android.net.Uri
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.Text
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.latin.TextRecognizerOptions
import java.text.Normalizer
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin

/**
 * A foto da DANFE lida pelo ML Kit (modelo latino embutido), no aparelho (#99). O mesmo formato do iPhone, o que o
 * servidor espera em `ocr.ler_linhas`: largura, altura e linhas com `texto`, `confianca` e `caixa` (4 cantos [x, y] em
 * pixels, na ordem do texto). A rotação gravada na foto (EXIF) já vale: as medidas são as da foto como a pessoa a vê.
 *
 * É o mesmo tratamento do Leitor.swift (o do iPhone), pelas mesmas razões: uma passada na foto inteira perde o texto
 * miúdo, então há também quatro faixas horizontais com sobreposição, juntadas sem repetir linha e sem as que o corte
 * partiu; a linha que as duas passadas leram diferente sai com `confianca` 0; a borda da tabela lida como letra de outro
 * alfabeto sai do texto; número, CPF e CNPJ saem do texto vizinho; e as fileiras da tabela ganham o mesmo centro.
 */
private class L(var t: String, var c: Double, var q: List<DoubleArray>)

private val PT = "ÁÀÂÃÉÊÍÓÔÕÚÜÇáàâãéêíóôõúüç°ºª".toSet()
private val ACENTO_COLADO = "ÁÀÂÃÉÊÍÓÔÕÚÇ".toSet()
private val CIRILICO = mapOf(
  'С' to 'C', 'Е' to 'E', 'Р' to 'P', 'О' to 'O', 'А' to 'A', 'Т' to 'T', 'Н' to 'H', 'К' to 'K', 'М' to 'M', 'В' to 'B', 'Х' to 'X',
  'с' to 'c', 'е' to 'e', 'о' to 'o', 'р' to 'p', 'а' to 'a',
)
private val NUMERO = Regex("^\\d{1,3}(?:\\.\\d{3})*,\\d+$|^\\d+,\\d+$|^\\d{3}\\.\\d{3}\\.\\d{3}-\\d{2}$|^\\d{2}\\.\\d{3}\\.\\d{3}/\\d{4}-\\d{2}$")
private const val LADO_MAXIMO = 4096 // a foto maior cai à metade: 16 MP fica com 1728x2304, o tamanho das fotos medidas

private fun norma(t: String) =
  Normalizer.normalize(t, Normalizer.Form.NFD).replace(Regex("\\p{M}"), "").uppercase().filter { it.isLetterOrDigit() }

/** Tira o que o ML Kit lê na borda da tabela: letra de outro alfabeto, irmã cirílica, vogal acentuada colada a número. */
private fun limpar(t: String): String {
  val saida = StringBuilder()
  for (original in t) {
    val c = CIRILICO[original] ?: original
    if (c.code >= 128 && c !in PT) continue
    if (c in ACENTO_COLADO && saida.isNotEmpty() && saida.last().isDigit()) continue
    saida.append(c)
  }
  return saida.toString().trim()
}

private fun caixa(q: List<DoubleArray>) = doubleArrayOf(q.minOf { it[0] }, q.minOf { it[1] }, q.maxOf { it[0] }, q.maxOf { it[1] })

/** Quanto da menor caixa está dentro da outra. */
private fun dentro(a: List<DoubleArray>, b: List<DoubleArray>): Double {
  val r = caixa(a)
  val s = caixa(b)
  val i = max(0.0, min(r[2], s[2]) - max(r[0], s[0])) * max(0.0, min(r[3], s[3]) - max(r[1], s[1]))
  val menor = min((r[2] - r[0]) * (r[3] - r[1]), (s[2] - s[0]) * (s[3] - s[1]))
  return if (menor > 0) i / menor else 0.0
}

/** Uma passada: as linhas do ML Kit, com o número ou o documento colado ao texto vizinho separado, no seu quadro. */
private fun passada(texto: Text, deslocaY: Double): List<L> {
  val saida = mutableListOf<L>()
  for (linha in texto.textBlocks.flatMap { it.lines }) {
    val cantos = linha.cornerPoints ?: continue
    fun quadro(q: List<DoubleArray>) = q.map { doubleArrayOf(it[0], it[1] + deslocaY) }
    val inteira = L(linha.text, linha.confidence.toDouble(), quadro(cantos.map { doubleArrayOf(it.x.toDouble(), it.y.toDouble()) }))
    val palavras = linha.elements
    // Células de número ou de CPF e CNPJ coladas ao texto: o número vira peça à parte, com a caixa dele.
    if (palavras.size < 2 || palavras.none { NUMERO.matches(it.text) } || palavras.any { it.cornerPoints == null }) {
      saida.add(inteira)
      continue
    }
    val corridas = mutableListOf<MutableList<Text.Element>>()
    for (p in palavras) {
      val num = NUMERO.matches(p.text)
      val ultima = corridas.lastOrNull()
      if (!num && ultima != null && !NUMERO.matches(ultima.last().text)) ultima.add(p) else corridas.add(mutableListOf(p))
    }
    for (corrida in corridas) {
      val a = corrida.first().cornerPoints!!
      val b = corrida.last().cornerPoints!!
      // esquerda de cima e de baixo da primeira palavra, direita de cima e de baixo da última
      val q = listOf(a[0], b[1], b[2], a[3]).map { doubleArrayOf(it.x.toDouble(), it.y.toDouble()) }
      saida.add(L(corrida.joinToString(" ") { it.text }, linha.confidence.toDouble(), quadro(q)))
    }
  }
  return saida
}

private fun altura(q: List<DoubleArray>) = hypot(q[3][0] - q[0][0], q[3][1] - q[0][1])
private fun comprimento(q: List<DoubleArray>) = hypot(q[1][0] - q[0][0], q[1][1] - q[0][1])

/** Células da mesma fileira (cabeçalho de duas linhas, número ao lado da descrição) vêm com o topo um pouco diferente, e o
 * servidor as parte em fileiras. Na folha desentortada, linhas com o centro a menos de meia altura (em cadeia) passam a ter
 * o mesmo centro. Só desloca na vertical. */
private fun agrupar(ls: List<L>): List<L> {
  if (ls.isEmpty()) return ls
  val alturas = ls.map { altura(it.q) }.sorted()
  val med = alturas[alturas.size / 2]
  if (med <= 0) return ls
  val angulos = ls.filter { comprimento(it.q) > 3 * altura(it.q) }.map { atan2(it.q[1][1] - it.q[0][1], it.q[1][0] - it.q[0][0]) }.sorted()
  val a = if (angulos.isEmpty()) 0.0 else angulos[angulos.size / 2]
  val c = cos(-a)
  val s = sin(-a)
  val ys = ls.map { l ->
    val cx = l.q.sumOf { it[0] } / 4
    val cy = l.q.sumOf { it[1] } / 4
    cx * s + cy * c
  }
  val ordem = ls.indices.sortedBy { ys[it] }
  var grupo = mutableListOf<Int>()
  fun fecha() {
    if (grupo.size > 1) {
      val alvo = grupo.map { ys[it] }.sorted().let { it[it.size / 2] }
      for (i in grupo) {
        val dy = alvo - ys[i]
        ls[i].q = ls[i].q.map { doubleArrayOf(it[0] - dy * sin(a), it[1] + dy * cos(a)) }
      }
    }
    grupo = mutableListOf()
  }
  for (i in ordem) {
    if (grupo.isNotEmpty() && ys[i] - ys[grupo.last()] > 0.45 * med) fecha()
    grupo.add(i)
  }
  fecha()
  return ls
}

/** A foto como a pessoa a vê (rotação do EXIF aplicada), com no máximo LADO_MAXIMO pixels no lado maior. */
private fun abrir(context: Context, uri: Uri): Bitmap {
  val rotacao = context.contentResolver.openInputStream(uri)!!.use {
    when (ExifInterface(it).getAttributeInt(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_NORMAL)) {
      ExifInterface.ORIENTATION_ROTATE_90 -> 90f
      ExifInterface.ORIENTATION_ROTATE_180 -> 180f
      ExifInterface.ORIENTATION_ROTATE_270 -> 270f
      else -> 0f
    }
  }
  val medidas = BitmapFactory.Options().apply { inJustDecodeBounds = true }
  context.contentResolver.openInputStream(uri)!!.use { BitmapFactory.decodeStream(it, null, medidas) }
  var passo = 1
  while (max(medidas.outWidth, medidas.outHeight) / passo > LADO_MAXIMO) passo *= 2
  val opcoes = BitmapFactory.Options().apply { inSampleSize = passo }
  val bitmap = context.contentResolver.openInputStream(uri)!!.use { BitmapFactory.decodeStream(it, null, opcoes) }!!
  if (rotacao == 0f) return bitmap
  return Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, Matrix().apply { postRotate(rotacao) }, true).also { bitmap.recycle() }
}

private fun ler(bitmap: Bitmap): Map<String, Any> {
  val leitor = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS)
  try {
    val w = bitmap.width.toDouble()
    val h = bitmap.height.toDouble()
    val todas = passada(Tasks.await(leitor.process(InputImage.fromBitmap(bitmap, 0))), 0.0).toMutableList()
    val n = 4
    val alt = 1.0 / n
    val sobreposicao = alt * 0.25
    for (i in 0 until n) {
      val y0 = max(0.0, i * alt - sobreposicao)
      val y1 = min(1.0, (i + 1) * alt + sobreposicao)
      val topo = (y0 * h).toInt()
      val faixa = Bitmap.createBitmap(bitmap, 0, topo, bitmap.width, max(1, (y1 * h).toInt() - topo))
      val achadas = try { passada(Tasks.await(leitor.process(InputImage.fromBitmap(faixa, 0))), topo.toDouble()) } finally { faixa.recycle() }
      val borda = 0.02 * (y1 - y0) * h
      for (l in achadas) {
        val r = caixa(l.q)
        val cortada = (y0 > 0 && r[1] < y0 * h + borda) || (y1 < 1 && r[3] > y1 * h - borda) // texto no corte pode vir partido
        if (cortada) continue
        val igual = todas.firstOrNull { dentro(it.q, l.q) > 0.5 }
        if (igual == null) todas.add(l)
        else if (norma(limpar(igual.t)) != norma(limpar(l.t))) igual.c = 0.0 // as duas passadas discordam: o servidor não confia
      }
    }
    val limpas = todas.map { it.t = limpar(it.t); it }.filter { it.t.isNotEmpty() }
    val linhas = agrupar(limpas).map {
      mapOf("texto" to it.t, "confianca" to it.c, "caixa" to it.q.map { p -> listOf(p[0], p[1]) })
    }
    return mapOf("largura" to w, "altura" to h, "linhas" to linhas)
  } finally {
    leitor.close()
  }
}

/** Lê fora da thread principal (o `Tasks.await` não pode ficar nela) e devolve por `aoLer` ou `aoFalhar`. */
fun lerLinhasMlKit(context: Context, uri: Uri, aoLer: (Map<String, Any>) -> Unit, aoFalhar: (Exception) -> Unit) {
  Thread {
    var bitmap: Bitmap? = null
    try {
      bitmap = abrir(context, uri)
      aoLer(ler(bitmap))
    } catch (e: Exception) {
      aoFalhar(e)
    } finally {
      bitmap?.recycle()
    }
  }.start()
}
