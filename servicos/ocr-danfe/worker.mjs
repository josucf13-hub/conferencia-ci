// Worker do OCR da DANFE (#69): tira a mensagem da OCI Queue, baixa a foto pela URL pré-assinada de leitura,
// lê pelo PP-OCRv6 small (ler.mjs) e devolve as linhas ao app (rota.emissor.ocr.receber).
//
// Roda em instâncias preemptible: a mensagem só sai da fila depois que o app recebeu o resultado. Se a
// instância some no meio, a mensagem volta a ficar visível quando vence a visibilidade e outro worker lê.
//
// Variáveis: OCR_FILA_OCID, OCR_FILA_ENDPOINT (messagesEndpoint da fila). Credencial: instance principal.
import * as common from 'oci-common';
import { QueueClient } from 'oci-queue';
import { fileURLToPath } from 'node:url';
import { abrirMotor, lerDocumento } from './ler.mjs';

export const VISIBILIDADE = 300; // segundos; na CPU do Mac de desenvolvimento, uma página levou uns 35 s
export const TENTATIVAS = 3; // na terceira entrega com falha, o app recebe "não leu" e a pessoa tira outra foto
// O mesmo limite de rota.emissor.ocr: o PDFium e o stb_image do OCR não abrem arquivo de terceiros maior que isso.
export const TAMANHO_MAXIMO = 15 * 1024 * 1024;

class FotoGrande extends Error {
  constructor() {
    super('foto maior que 15 MB');
  }
}

/** Uma mensagem da fila. Devolve true se ela pode sair da fila. */
export async function tratar(mensagem, ler) {
  const { foto, leitura, retorno } = JSON.parse(mensagem.content);
  let corpo;
  try {
    const resposta = await fetch(leitura);
    if (!resposta.ok) throw new Error(`a foto respondeu HTTP ${resposta.status}`);
    if (Number(resposta.headers.get('content-length')) > TAMANHO_MAXIMO) throw new FotoGrande();
    const bytes = new Uint8Array(await resposta.arrayBuffer());
    if (bytes.length > TAMANHO_MAXIMO) throw new FotoGrande();
    corpo = { foto, token: retorno.token, paginas: await ler(bytes) };
  } catch (erro) {
    if (!(erro instanceof FotoGrande) && mensagem.deliveryCount < TENTATIVAS) { // tentar de novo não a encolhe
      console.error(`foto ${foto}, entrega ${mensagem.deliveryCount}: ${erro.message}`);
      return false;
    }
    corpo = { foto, token: retorno.token, erro: erro.message };
  }
  const resposta = await fetch(retorno.url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(corpo),
  });
  // 403: o token já foi usado ou a foto já foi apagada; não há o que repetir.
  return resposta.ok || resposta.status === 403;
}

/** O laço do worker, até `parar()` dizer que sim (SIGTERM da preempção). */
export async function rodar({ fila, queueId, ler, parar, espera = 20 }) {
  while (!parar()) {
    const { getMessages } = await fila.getMessages({
      queueId,
      visibilityInSeconds: VISIBILIDADE,
      timeoutInSeconds: espera,
      limit: 1,
    });
    for (const mensagem of getMessages.messages) {
      if (await tratar(mensagem, ler)) await fila.deleteMessage({ queueId, messageReceipt: mensagem.receipt });
    }
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const provedor = await new common.InstancePrincipalsAuthenticationDetailsProviderBuilder().build();
  const fila = new QueueClient({ authenticationDetailsProvider: provedor });
  fila.endpoint = process.env.OCR_FILA_ENDPOINT;
  const motor = await abrirMotor();
  let parando = false;
  process.on('SIGTERM', () => (parando = true));
  try {
    await rodar({ fila, queueId: process.env.OCR_FILA_OCID, ler: (bytes) => lerDocumento(motor, bytes), parar: () => parando });
  } finally {
    await motor.close();
  }
}
