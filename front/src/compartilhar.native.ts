// Compartilha ou mostra um arquivo do servidor, no app instalado (#99). O PDF da Nota que está guardada no aparelho
// (guardadas.native.ts) abre sem sinal, como o service worker faz na web (#67). O que se abre fica sem cifra no cache por pouco tempo (ABERTOS, em cifrado.ts).
import { File } from 'expo-file-system';
import * as Sharing from 'expo-sharing';

import { buscar } from './api';
import { ABERTOS, gravarCifrado, lerCifrado, limparAbertos, pdfDe, vigia } from './cifrado';
import { recusaDoServidor } from './mensagem';

// O PDF guardado. O quebrado sai, para a próxima leitura com internet trazer outro.
async function guardado(url: string) {
  const arquivo = pdfDe(url);
  if (!arquivo.exists) return undefined;
  return lerCifrado(arquivo).catch(() => void arquivo.delete());
}

async function baixar(url: string, tipo: string, daNota: boolean, vale: () => boolean) {
  let resposta: Response;
  try {
    resposta = await buscar(url, { headers: { Accept: `${tipo}, application/json` } });
  } catch (erro) {
    const copia = daNota && erro instanceof TypeError ? await guardado(url) : undefined;
    if (copia) return copia;
    throw erro;
  }
  if (!resposta.ok) {
    const copia = daNota && resposta.status >= 500 ? await guardado(url) : undefined; // servidor fora do ar vale como sem sinal
    if (copia) return copia;
    throw recusaDoServidor(await resposta.json().catch(() => ({})));
  }
  const conteudo = new Uint8Array(await resposta.arrayBuffer());
  // Só atualiza a Nota que já está guardada, e sem espaço para a cópia o PDF abre assim mesmo.
  if (daNota && pdfDe(url).parentDirectory.exists) await gravarCifrado(pdfDe(url), conteudo, vale).catch(() => undefined);
  return conteudo;
}

// Com `guardar` falso (o contador convidado, que pode perder o acesso, #125), sem sinal não abre cópia nenhuma.
async function trazer(url: string, nome: string, tipo: string, guardar: boolean) {
  const vale = vigia();
  const conteudo = await baixar(url, tipo, guardar && tipo === 'application/pdf', vale);
  if (!vale()) throw new Error('Sua sessão terminou. Entre de novo.');
  // Daqui ao fim sem espera: o Sair não entra no meio.
  limparAbertos();
  ABERTOS.create({ idempotent: true, intermediates: true });
  const arquivo = new File(ABERTOS, nome);
  arquivo.create({ overwrite: true });
  arquivo.writeSync(conteudo);
  return arquivo;
}

const mandar = (arquivo: File, nome: string, tipo: string) => Sharing.shareAsync(arquivo.uri, { mimeType: tipo, dialogTitle: nome });

export async function compartilhar(url: string, nome: string, tipo: string, _soBaixar = false, guardar = true) {
  await mandar(await trazer(url, nome, tipo, guardar), nome, tipo);
  return 'compartilhado';
}

// O navegador não tem o token do app, então o XML também vai pela folha de compartilhar.
export const abrir = compartilhar;

// No visualizador do sistema. Sem app de PDF no Android, vai para a folha de compartilhar.
export async function verPdf(url: string, nome: string, tipo: string) {
  const arquivo = await trazer(url, nome, tipo, true);
  await arquivo.preview({ mimeType: tipo, title: nome }).catch(() => mandar(arquivo, nome, tipo));
}
