// Os arquivos cifrados do app instalado (#99): em AES-GCM, na área privada do app, com a chave no cofre do sistema. Guarda
// os rascunhos (rascunho-guardado.native.ts) e as Notas que abrem sem internet (guardadas.native.ts).
import { AESEncryptionKey, AESSealedData, aesDecryptAsync, aesEncryptAsync, randomUUID } from 'expo-crypto';
import { Directory, File, Paths } from 'expo-file-system';

import { gravar, ler } from './cofre';

let gerando: Promise<AESEncryptionKey> | undefined; // dois arquivos juntos, no primeiro uso, ficam com a mesma chave
const chave = () =>
  (gerando ??= (async () => {
    const guardada = await ler('rascunhos');
    if (guardada) return AESEncryptionKey.import(guardada, 'hex');
    const nova = await AESEncryptionKey.generate();
    await gravar('rascunhos', await nova.encoded('hex'));
    return nova;
  })().finally(() => {
    gerando = undefined;
  }));

/** Escreve à parte e troca no fim: se o app fechar no meio ou faltar espaço, o arquivo anterior continua inteiro.
 * `vale` é conferido na hora da troca: o que acabou de ser apagado não volta. */
export async function gravarCifrado(destino: File, claro: Uint8Array, vale = () => true) {
  const selado = await aesEncryptAsync(claro, await chave());
  const parte = new File(Paths.cache, randomUUID());
  const { uri } = parte; // depois da troca, `parte` passa a ser o destino
  try {
    parte.create();
    await parte.write((await selado.combined()) as Uint8Array);
    if (!vale()) return;
    destino.parentDirectory.create({ idempotent: true, intermediates: true });
    parte.moveSync(destino, { overwrite: true });
  } finally {
    const sobra = new File(uri);
    if (sobra.exists) sobra.delete();
  }
}

/** Falha se o arquivo está quebrado ou veio no backup de outro celular, sem a chave. */
export const lerCifrado = async (arquivo: File) =>
  (await aesDecryptAsync(AESSealedData.fromCombined(await arquivo.bytes()), await chave())) as Uint8Array;

/** Uma pasta por Nota: `nota` e os PDF dela. */
export const NOTAS = new Directory(Paths.document, 'notas');
/** O que o app mostra ou manda (PDF, XML, ZIP, foto), sem cifra, para o visualizador ou o outro app ler. */
export const ABERTOS = new Directory(Paths.cache, 'abertos');
const HORA = 3_600_000;

// O que as versões anteriores deixavam sem cifra: a pasta dos PDF e, soltos no cache, os arquivos com os nomes que o app dá.
const ANTIGA = new Directory(Paths.document, 'pdf');
const SOLTOS =
  /^(meus-dados\.html|minhas-notas\.zip|(notas|documentos|resumo)-\d{4}-\d{2}\.\w+|(DACTE|DAMDFE|DANFSe)-\w+\.pdf|(CTe|MDFe|NFSe)-\w+\.xml|procEvento-[\w-]+\.xml|comprovante-[\w-]+\.\w+|[a-z0-9]{10}\.jpg)$/;

// As pastas do cache deste app em que o Expo põe a cópia do que a pessoa escolheu ou fotografou.
const ESCOLHIDOS = ['DocumentPicker', 'ImagePicker', 'Camera'].map((nome) => new Directory(Paths.cache, nome));

const apagarPastas = (pastas: Directory[]) => {
  for (const pasta of pastas) if (pasta.exists) pasta.delete();
};

/** Assim que o app lê o arquivo escolhido ou a foto, a cópia sai. Se não der, sai no Sair. */
export function esquecerEscolhidos() {
  try {
    apagarPastas(ESCOLHIDOS);
  } catch {}
}

// O caminho sem `..` e sem o /private do iPhone, em que /var e /private/var são o mesmo lugar.
const caminho = (uri: string) => decodeURIComponent(new URL(uri).pathname).replace(/^\/private(?=\/var\/)/, '').replace(/\/+$/, '');

/** A cópia que o seletor do iPhone entrega, na pasta temporária do app. O Paths não dá essa pasta, que fica ao lado de
 * Library/Caches, o Paths.cache. Fora dela pode ser o original da pessoa: não apaga. */
export function esquecerCopia(uri: string) {
  try {
    const cache = caminho(Paths.cache.uri);
    const temporaria = cache.replace(/\/Library\/Caches$/, '/tmp');
    const copia = caminho(uri);
    if (temporaria === cache || !copia.startsWith(`${temporaria}/`) || copia.split('/').includes('..')) return;
    const arquivo = new File(uri);
    if (arquivo.exists) arquivo.delete();
  } catch {} // o iPhone limpa essa pasta sozinho
}

/** Ao abrir o app e antes de abrir outro arquivo. Quem recebeu ainda pode estar lendo, e ninguém avisa quando termina:
 * o aberto sai na hora seguinte. */
export function limparAbertos() {
  try {
    if (ABERTOS.exists) for (const velho of ABERTOS.list() as File[]) if (Date.now() - (velho.lastModified ?? 0) > HORA) velho.delete();
    apagarPastas([ANTIGA]);
    if (Paths.cache.exists) for (const f of Paths.cache.list()) if (f instanceof File && SOLTOS.test(f.name)) f.delete();
  } catch {} // não apagou agora: o app abre do mesmo jeito, e tenta de novo na próxima
}

let geracao = 0;
/** Diz se quem começou ainda é quem está no app: um download que termina depois do Sair não fica nem abre. */
export function vigia() {
  const minha = geracao;
  return () => minha === geracao;
}

/** Ao Sair, ao excluir a conta, quando a sessão acaba e quando outra pessoa entra: as Notas e todo arquivo aberto. */
export function apagarNotas() {
  geracao++;
  apagarPastas([NOTAS, ABERTOS]);
  esquecerEscolhidos();
  limparAbertos();
  try {
    apagarPastas([new Directory(Paths.cache, 'expo-sharing-tmp')]); // o atalho que a folha do iPhone faz do arquivo mandado
  } catch {} // o próprio Expo pode estar limpando a pasta agora
}

/** A pasta de uma viagem da frota, à parte das Notas de quem emite. */
export const VIAGEM = 'viagem-';

/** O PDF guardado, pelo mesmo endereço em que é baixado (urlDe, em nota/comum.tsx). */
export function pdfDe(url: string) {
  const nota = new URLSearchParams(url.split('?')[1]).get('nota')!;
  return new File(NOTAS, url.includes('.viagens.') ? VIAGEM + nota : nota, url.slice(url.lastIndexOf('.') + 1).replace(/[^\w-]/g, '_'));
}
