import Foundation
import ImageIO
import Vision

struct L { var t: String; var c: Double; var q: [[Double]] }
let PT = Set("ÁÀÂÃÉÊÍÓÔÕÚÜÇáàâãéêíóôõúüç°ºª")
let CIRILICO: [Character: Character] = ["С": "C", "Е": "E", "Р": "P", "О": "O", "А": "A", "Т": "T", "Н": "H", "К": "K", "М": "M", "В": "B", "Х": "X", "с": "c", "е": "e", "о": "o", "р": "p", "а": "a"]
/// O Vision lê a borda vertical da tabela como letra de outro alfabeto (ł, ą, Ś) e troca letras por irmãs do cirílico.
func limpar(_ t: String) -> String {
  var saida: [Character] = []
  for c in t {
    let c = CIRILICO[c] ?? c
    guard c.isASCII || PT.contains(c) else { continue }
    // Vogal acentuada colada ao fim de um número ("10063021Í"): é a borda da tabela, não texto.
    if "ÁÀÂÃÉÊÍÓÔÕÚÇ".contains(c), let ant = saida.last, ant.isNumber { continue }
    saida.append(c)
  }
  return String(saida).trimmingCharacters(in: .whitespaces)
}
/// Células da mesma fileira (cabeçalho de tabela de duas linhas, número ao lado da descrição) vêm com o topo um pouco
/// diferente, e o servidor as parte em fileiras. Na folha já desentortada, linhas com o centro a menos de meia altura
/// uma da outra (em cadeia) passam a ter o mesmo centro. Só desloca na vertical; o texto e o tamanho não mudam.
func agrupar(_ ls: [L]) -> [L] {
  func alt(_ q: [[Double]]) -> Double { hypot(q[3][0] - q[0][0], q[3][1] - q[0][1]) }
  func comp(_ q: [[Double]]) -> Double { hypot(q[1][0] - q[0][0], q[1][1] - q[0][1]) }
  let alts = ls.map { alt($0.q) }.sorted()
  guard !alts.isEmpty, alts[alts.count / 2] > 0 else { return ls }
  let med = alts[alts.count / 2]
  let ang = ls.filter { comp($0.q) > 3 * alt($0.q) }.map { atan2($0.q[1][1] - $0.q[0][1], $0.q[1][0] - $0.q[0][0]) }.sorted()
  let a = ang.isEmpty ? 0 : ang[ang.count / 2]
  let c = cos(-a), s = sin(-a)
  let centros = ls.map { l -> (Double, Double) in
    let cx = l.q.map { $0[0] }.reduce(0, +) / 4, cy = l.q.map { $0[1] }.reduce(0, +) / 4
    return (cx * c - cy * s, cx * s + cy * c)
  }
  let ordem = ls.indices.sorted { centros[$0].1 < centros[$1].1 }
  var out = ls
  var grupo: [Int] = []
  func fecha() {
    guard grupo.count > 1 else { grupo = []; return }
    let ys = grupo.map { centros[$0].1 }.sorted()
    let alvo = ys[ys.count / 2]
    for i in grupo {
      let dy = alvo - centros[i].1
      out[i].q = out[i].q.map { [$0[0] - dy * sin(a), $0[1] + dy * cos(a)] }
    }
    grupo = []
  }
  for i in ordem {
    if let u = grupo.last, centros[i].1 - centros[u].1 > 0.45 * med { fecha() }
    grupo.append(i)
  }
  fecha()
  return out
}
func norma(_ t: String) -> String {
  t.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: nil).uppercased().filter { $0.isLetter || $0.isNumber }
}
func rect(_ q: [[Double]]) -> (Double, Double, Double, Double) {
  let xs = q.map { $0[0] }, ys = q.map { $0[1] }
  return (xs.min()!, ys.min()!, xs.max()!, ys.max()!)
}
func iou(_ a: [[Double]], _ b: [[Double]]) -> Double {
  let r = rect(a), s = rect(b)
  let w = max(0, min(r.2, s.2) - max(r.0, s.0)), h = max(0, min(r.3, s.3) - max(r.1, s.1))
  let i = w * h, menor = min((r.2 - r.0) * (r.3 - r.1), (s.2 - s.0) * (s.3 - s.1))
  return menor > 0 ? i / menor : 0  // quanto da menor caixa está dentro da outra
}
func passada(_ img: CGImage, _ ori: CGImagePropertyOrientation, _ w: Double, _ h: Double, roi: CGRect?) throws -> [L] {
  let p = VNRecognizeTextRequest()
  p.recognitionLevel = .accurate; p.usesLanguageCorrection = false
  if let idiomas = try? p.supportedRecognitionLanguages(), idiomas.contains("pt-BR") { p.recognitionLanguages = ["pt-BR"] }
  if let roi = roi { p.regionOfInterest = roi }
  try VNImageRequestHandler(cgImage: img, orientation: ori, options: [:]).perform([p])
  return (p.results ?? []).flatMap { a -> [L] in
    guard let m = a.topCandidates(1).first else { return [] }
    func caixa(_ o: VNRectangleObservation) -> [[Double]] {
      [o.topLeft, o.topRight, o.bottomRight, o.bottomLeft].map { [Double($0.x) * w, (1 - Double($0.y)) * h] }
    }
    let inteira = L(t: m.string, c: Double(m.confidence), q: caixa(a))
    // Célula de número ou de CPF e CNPJ colada ao texto vizinho ("CSOSN 0102 10,0000"): separa o número, com a caixa dele.
    let s = m.string
    var runs: [(Range<String.Index>, Bool)] = []
    var i = s.startIndex
    while i < s.endIndex {
      while i < s.endIndex, s[i] == " " { i = s.index(after: i) }
      var j = i
      while j < s.endIndex, s[j] != " " { j = s.index(after: j) }
      if i < j {
        let tok = s[i..<j]
        let num = tok.range(of: #"^\d{1,3}(?:\.\d{3})*,\d+$|^\d+,\d+$|^\d{3}\.\d{3}\.\d{3}-\d{2}$|^\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}$"#, options: .regularExpression) != nil
        if !num, let ult = runs.last, !ult.1 { runs[runs.count - 1].0 = ult.0.lowerBound..<j } else { runs.append((i..<j, num)) }
      }
      i = j
    }
    if runs.count < 2 || !runs.contains(where: { $0.1 }) { return [inteira] }
    let pedacos = runs.compactMap { r -> L? in
      guard let o = try? m.boundingBox(for: r.0) else { return nil }
      return L(t: String(s[r.0]), c: Double(m.confidence), q: caixa(o))
    }
    return pedacos.count == runs.count ? pedacos : [inteira]
  }
}

enum LeitorErro: Error {
  case semImagem
}

/// A foto da DANFE lida pelo Vision, no aparelho (#99). Devolve o que o servidor espera em `ocr.ler_linhas`:
/// `{largura, altura, linhas: [{texto, confianca, caixa: [[x, y] x 4]}]}`, em pixels com o y para baixo, os cantos na ordem
/// do texto (esquerda de cima, direita de cima, direita de baixo, esquerda de baixo). A rotação gravada na foto (EXIF)
/// já vale: as medidas são as da foto como a pessoa a vê. Sem depender do Expo, para o teste no Mac.
///
/// Uma passada na foto inteira perde o texto miúdo (o cabeçalho "DESCRIÇÃO DO PRODUTO / SERVIÇO", o peso). Por isso
/// há também quatro faixas horizontais com sobreposição, juntadas sem repetir linha e sem as que o corte partiu. Linha que
/// as duas passadas leram diferente sai com `confianca` 0.
func lerLinhasVision(url: URL) throws -> [String: Any] {
  guard let fonte = CGImageSourceCreateWithURL(url as CFURL, nil),
        let imagem = CGImageSourceCreateImageAtIndex(fonte, 0, nil) else { throw LeitorErro.semImagem }
  let propriedades = CGImageSourceCopyPropertiesAtIndex(fonte, 0, nil) as? [CFString: Any]
  let orientacao = (propriedades?[kCGImagePropertyOrientation] as? UInt32).flatMap(CGImagePropertyOrientation.init(rawValue:)) ?? .up
  let deitada: Set<CGImagePropertyOrientation> = [.left, .right, .leftMirrored, .rightMirrored]
  let w = Double(deitada.contains(orientacao) ? imagem.height : imagem.width)
  let h = Double(deitada.contains(orientacao) ? imagem.width : imagem.height)

  var todas = try passada(imagem, orientacao, w, h, roi: nil)
  let n = 4
  let alt = 1.0 / Double(n), sob = alt * 0.25
  for i in 0..<n {
    let y0 = max(0, Double(i) * alt - sob), y1 = min(1, Double(i + 1) * alt + sob)
    let roi = CGRect(x: 0, y: 1 - y1, width: 1, height: y1 - y0)
    for var l in try passada(imagem, orientacao, w, h, roi: roi) {
      // O Vision devolve o y relativo ao recorte.
      l.q = l.q.map { [$0[0], (y0 + (($0[1] / h) * (y1 - y0))) * h] }
      let r = rect(l.q), borda = 0.02 * (y1 - y0) * h
      let cortada = (y0 > 0 && r.1 < y0 * h + borda) || (y1 < 1 && r.3 > y1 * h - borda) // texto no corte pode vir partido
      if cortada { continue }
      if let i = todas.firstIndex(where: { iou($0.q, l.q) > 0.5 }) {
        // As duas passadas leram a mesma linha: se o texto discorda, a confiança vai a 0 e o servidor não confia na descrição.
        if norma(limpar(todas[i].t)) != norma(limpar(l.t)) { todas[i].c = 0 }
        continue
      }
      todas.append(l)
    }
  }
  todas = agrupar(todas.map { var l = $0; l.t = limpar(l.t); return l }.filter { !$0.t.isEmpty })
  let linhas: [[String: Any]] = todas.map { ["texto": $0.t, "confianca": $0.c, "caixa": $0.q] }
  return ["largura": w, "altura": h, "linhas": linhas]
}
