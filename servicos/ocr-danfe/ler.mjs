// Leitura da foto ou do PDF escaneado da DANFE pelo PP-OCRv6 small (issue #39), sem rede: a imagem e o
// texto não saem da infraestrutura. Quem interpreta as linhas é o app (rota.emissor.danfe.ler_ocr).
//
// Linha de comando (o teste do app usa): node ler.mjs < foto.jpg > paginas.json
import { createDocumentEngine } from '@arcships/light-ocr';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

// shortcut: CPU em todo lugar (o worker preemptible não tem GPU), trocar por OCR_PROVEDOR=auto se tiver.
export const abrirMotor = () =>
  createDocumentEngine({ engineOptions: { execution: { provider: process.env.OCR_PROVEDOR || 'cpu' } } });

/** Foto (JPEG, PNG, WebP) ou PDF -> [{largura, altura, linhas: [{texto, confianca, caixa: [[x, y] x 4]}]}]. */
export async function lerDocumento(motor, bytes) {
  const paginas = [];
  for await (const p of motor.recognizeDocument(new Uint8Array(bytes), { maxPages: 5 })) {
    paginas.push({
      largura: p.width,
      altura: p.height,
      linhas: p.lines.map((l) => ({ texto: l.text, confianca: l.confidence, caixa: l.box.map((c) => [c.x, c.y]) })),
    });
  }
  return paginas;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const motor = await abrirMotor();
  try {
    process.stdout.write(JSON.stringify(await lerDocumento(motor, readFileSync(0))));
  } finally {
    await motor.close();
  }
}
