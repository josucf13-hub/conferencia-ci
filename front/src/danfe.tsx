// Leitura da DANFE (#56): código de barras pela câmera, PDF e sugestão de quem paga. A tela Criar nota usa
// estas peças; o servidor (rota/emissor/danfe.py) confere de novo e sugere. Contrato em pesquisa/danfe.md.
import { BrowserMultiFormatReader, type IScannerControls } from '@zxing/browser';
import {
  BarcodeFormat,
  BinaryBitmap,
  DecodeHintType,
  HybridBinarizer,
  MultiFormatReader,
  RGBLuminanceSource,
} from '@zxing/library';
import * as DocumentPicker from 'expo-document-picker';
import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, Text, View, type TextStyle } from 'react-native';

import { buscar, chamar } from './api';
import './code128';
import { desenhar, emCinza, escolherFoto, LADO_DA_NITIDEZ, nitidez, TREMIDA } from './foto';
import { alvo, cor, raio } from './tema';
import { porque } from './mensagem';

// O código de barras da DANFE é Code 128 com a chave (MOC, Anexo II); ler só ele evita leitura falsa.
const DICAS = new Map<DecodeHintType, unknown>([
  [DecodeHintType.POSSIBLE_FORMATS, [BarcodeFormat.CODE_128]],
  [DecodeHintType.TRY_HARDER, true],
]);
// cUF e AAMM, o CNPJ (alfanumérico desde a NT 2025.001), modelo, série, número, tpEmis, código e dígito.
const CHAVE = /^\d{6}[0-9A-Z]{14}\d{24}$/;

export type Conferencia = { chave: string; erro?: string | null; outra_nota?: string | null; aviso?: string; divergencia?: string | null };
export type Sugestao = {
  subcontratacao: boolean;
  toma: '0' | '3' | '4' | null;
  tomador?: { documento: string; nome?: string };
  motivo: string;
};
type Parte = Record<string, string | null | undefined>;
// O que rota.emissor.danfe.ler_arquivo devolve (test_danfe.py): os campos para a pessoa conferir.
export type Leitura = {
  chave: string;
  remetente: Parte;
  destinatario: Parte;
  transportador: Parte;
  modalidade?: string | null;
  valor_carga?: number | null;
  valor_frete?: number | null; // o quadro VALOR DO FRETE, só quando é maior que zero
  peso?: number | null;
  produto?: string | null;
  ncm?: string | null;
  itens: { descricao: string; ncm?: string | null; quantidade: number; valor: number }[];
  origem: 'xml' | 'texto' | 'ocr';
  foto?: string; // OCR (#69): vai no salvar da Nota, que apaga a foto
  conferencia: Conferencia;
  sugestao: Sugestao;
};

/** O código de barras e o número impresso são chaves diferentes: a pessoa diz qual é a do papel, e `com` lê de novo com ela. */
export type Duvida = { duvida: Conferencia[]; com: (chave: string) => Promise<Leitura> };
export type Lido = Leitura | Duvida;

// Dígito da chave: módulo 11, pesos 2 a 9 da direita; resto 0 ou 1 dá 0 (o mesmo de rota/emissor/dfe.py).
export function digito(base: string) {
  const soma = [...base].reverse().reduce((s, c, i) => s + (c.charCodeAt(0) - 48) * (2 + (i % 8)), 0);
  const resto = soma % 11;
  return resto < 2 ? '0' : String(11 - resto);
}

// O modelo na chave: a NF-e da DANFE e, na subcontratação (#86), o CT-e e o MDF-e da transportadora.
const MODELO: Record<string, { da: string; uma: string; impresso: string }> = {
  '55': { da: 'da NF-e', uma: 'uma NF-e', impresso: 'da DANFE' },
  '57': { da: 'do CT-e', uma: 'um CT-e', impresso: 'do CT-e da transportadora' },
  '58': { da: 'do MDF-e', uma: 'um MDF-e', impresso: 'do MDF-e da transportadora' },
};

// A conferência que dá para fazer no aparelho, sem sinal. A de chave repetida é do servidor (conferirChave).
export function conferirNoAparelho(texto: string, modelo = '55'): Conferencia {
  const chave = texto.toUpperCase().replace(/[^0-9A-Z]/g, '');
  const m = MODELO[modelo];
  if (!CHAVE.test(chave)) return { chave, erro: `A chave ${m.da} tem 44 posições; esta tem ${chave.length}.` };
  if (chave.slice(20, 22) !== modelo) return { chave, erro: `Esta chave não é de ${m.uma}. Leia o código de barras ${m.impresso}.` };
  if (digito(chave.slice(0, 43)) !== chave[43])
    return { chave, erro: 'O último número da chave não confere. Leia de novo ou digite a chave.' };
  return { chave, erro: null };
}

export const conferirChave = (chave: string, nota?: string): Promise<Conferencia> =>
  chamar('rota.emissor.danfe.conferir_chave', { chave, nota });

// `arquivo`: o XML da NF-e ou o PDF da DANFE, em base64. Volta com os campos para a pessoa conferir, `conferencia` da chave e `sugestao`.
// `chave`: a do código de barras, já lida. Se a impressa for outra, volta a Duvida.
export const lerArquivo = async (arquivo: string, nota?: string, chave?: string): Promise<Lido> => {
  const lida = await chamar('rota.emissor.danfe.ler_arquivo', { arquivo, nota, chave });
  return lida.duvida ? { duvida: lida.duvida, com: (certa) => chamar('rota.emissor.danfe.ler_arquivo', { arquivo, nota, chave: certa, conferida: true }) } : lida;
};

// A DANFE escolhida no Início, que Criar nota lê ao abrir (src/nota/comecar.tsx).
/** `aoEscolher` leva a foto, se foi uma: a tela mostra a própria folha enquanto lê. */
export type Ler = (aoEscolher: (foto?: File) => Promise<void>, chave?: string) => Promise<Lido | undefined>;
let levada: Ler | undefined;
export const levarDanfe = (ler: Ler) => void (levada = ler);
export function pegarDanfe() {
  const ler = levada;
  levada = undefined;
  return ler;
}

const ARQUIVO_DA_NOTA = ['application/pdf', 'text/xml', 'application/xml', '.xml']; // o servidor olha o conteúdo, não o nome

// O seletor de arquivo e a leitura. undefined se a pessoa desistiu.
export async function escolherArquivo() {
  // shortcut: o base64 do seletor só existe na web (o app sai por build:web); no nativo, ler com expo-file-system.
  const escolha = await DocumentPicker.getDocumentAsync({ type: ARQUIVO_DA_NOTA, base64: true });
  return escolha.assets?.[0]?.base64;
}
export async function escolherELerArquivo(nota?: string, aoEscolher?: () => void | Promise<void>, chave?: string) {
  const arquivo = await escolherArquivo();
  if (arquivo) await aoEscolher?.();
  return arquivo ? lerArquivo(arquivo, nota, chave) : undefined;
}

// Foto da DANFE (#69): sobe direto para o Object Storage pela URL pré-assinada (sem o cookie do app), o OCR
// roda na fila e a tela pergunta até sair. Volta com `foto`, que vai no salvar da Nota para o servidor apagá-la.
export const ESPERA_OCR = 1500;
const VOLTAS_OCR = 120; // uns 3 minutos

/** `aoEscolher`: chamado quando a pessoa já escolheu o arquivo, para a tela mostrar que está lendo. */
export async function fotografarELer(nota?: string, aoEscolher?: (foto?: File) => void | Promise<void>, camera = true, chave?: string) {
  // shortcut: o File do seletor só existe na web (o app sai por build:web); no nativo, subir com expo-file-system.
  const foto = await escolherFoto(camera);
  if (!foto) return undefined;
  await aoEscolher?.(foto);
  return lerFoto(foto, nota, chave);
}

const LADO_DA_FOTO = 4000; // 12 MP, o que a câmera do celular tira
const MAIOR_FOTO = 8 * 1024 * 1024; // o que o leitor da Oracle aceita por arquivo
let avisouTremida = false;

/** A foto pronta para subir, em JPEG e no tamanho que o leitor aceita, e a chave do código de barras impresso, se deu
 *  para ler. A tremida volta um aviso uma vez; a seguinte passa, porque a pessoa já tentou. */
export async function prepararFoto(foto: File): Promise<{ foto: Blob; chave?: string }> {
  if (typeof createImageBitmap !== 'function') return { foto };
  const tela = await desenhar(foto, LADO_DA_FOTO).catch(() => undefined);
  if (!tela) return { foto }; // o navegador não abre este formato: o servidor diz quais aceita
  const menor = await desenhar(tela, LADO_DA_NITIDEZ, 'min');
  avisouTremida = !avisouTremida && nitidez(emCinza(menor), menor.width, menor.height) < TREMIDA;
  if (avisouTremida) throw new Error('A foto saiu tremida. Apoie o celular e tire outra. Se sair igual, o app lê assim mesmo.');
  const chave = lerImagem(emCinza(tela), tela.width, tela.height);
  let pronta: Blob | null = null;
  for (const qualidade of [0.9, 0.7, 0.5]) {
    pronta = await new Promise((pronto) => tela.toBlob(pronto, 'image/jpeg', qualidade));
    if (pronta && pronta.size <= MAIOR_FOTO) break;
  }
  return { foto: pronta ?? foto, chave: chave && !chave.erro ? chave.chave : undefined };
}

/** A foto pronta que não chegou, com o servidor do app respondendo: `deNovo` manda a mesma. */
export class NaoSubiu extends Error {
  constructor(readonly deNovo: () => Promise<Lido>, readonly foto: File) {
    super('A foto não subiu. Tente de novo, leia o código de barras ou digite os 44 números.');
  }
}

/** Sobe a foto e devolve o nome dela no servidor; undefined se ela não chegou. */
export async function subirFoto(foto: Blob): Promise<string | undefined> {
  const envio = await chamar('rota.emissor.ocr.pedir_envio', { tipo: foto.type });
  // Sem o `buscar`: este endereço não é do app, e a queda dele não quer dizer que falta sinal.
  const subiu = await fetch(envio.url, { method: envio.metodo, headers: envio.cabecalhos, body: foto, credentials: 'omit' }).catch(() => null);
  if (!subiu) await buscar('/api/method/ping'); // sem internet, quem falha é este, e a tela vira "Sem sinal"
  return subiu?.ok ? envio.foto : undefined;
}

/** Pede a leitura a `modulo` e espera a fila. Quando o OCR não leu, a resposta traz `erro` e o chamar lança a mensagem. */
export async function esperarLeitura(modulo: string, pedido: Record<string, string>) {
  let lida = await chamar(`${modulo}.ler`, pedido);
  for (let volta = 0; lida.situacao === 'Na fila'; volta++) {
    if (volta === VOLTAS_OCR) throw new Error('A leitura da foto está demorando. Tente de novo ou leia o código de barras.');
    await new Promise((pronto) => setTimeout(pronto, ESPERA_OCR));
    lida = await chamar(`${modulo}.resultado?${new URLSearchParams(pedido)}`);
  }
  return lida;
}

export async function lerFoto(original: File, nota?: string, codigo?: string): Promise<Lido> {
  const { foto: pronta, chave: daFoto } = await prepararFoto(original);
  const chave = codigo ?? daFoto;
  const foto = await subirFoto(pronta);
  if (!foto) throw new NaoSubiu(() => lerFoto(original, nota, codigo), original);
  const pedido = { foto, ...(nota ? { nota } : {}), ...(chave ? { chave } : {}) };
  const lida = await esperarLeitura('rota.emissor.ocr', pedido);
  if (lida.duvida) return { duvida: lida.duvida, com: (certa) => chamar(`rota.emissor.ocr.resultado?${new URLSearchParams({ ...pedido, chave: certa, conferida: '1' })}`) };
  return lida;
}

export const sugerirQuemPaga = (modalidade?: string, transportador_documento?: string, transportador_nome?: string): Promise<Sugestao> =>
  chamar('rota.emissor.danfe.sugerir_quem_paga', { modalidade, transportador_documento, transportador_nome });

// Lê a chave de uma imagem em tons de cinza (um byte por pixel). Usada nos testes e para foto já tirada.
export function lerImagem(cinza: Uint8ClampedArray, largura: number, altura: number) {
  const leitor = new MultiFormatReader();
  leitor.setHints(DICAS);
  try {
    // `decode` jogaria as dicas fora.
    const texto = leitor.decodeWithState(new BinaryBitmap(new HybridBinarizer(new RGBLuminanceSource(cinza, largura, altura)))).getText();
    return conferirNoAparelho(texto);
  } catch {
    return null; // nenhum código de barras na imagem
  }
}

// Câmera de trás no vídeo dado. Chama `aoLer` com cada chave que passa na conferência do aparelho.
export async function lerDaCamera(video: HTMLVideoElement, aoLer: (c: Conferencia) => void, aoErrar: (erro: string) => void, modelo = '55') {
  const leitor = new BrowserMultiFormatReader(DICAS, { delayBetweenScanAttempts: 150 });
  // A 640 x 480, o padrão, o código da DANFE só tem pixels bastantes se encher o quadro.
  const camera = { facingMode: 'environment', width: { ideal: 1920 }, height: { ideal: 1080 } };
  return leitor.decodeFromConstraints({ video: camera }, video, (resultado) => {
    if (!resultado) return;
    const conferida = conferirNoAparelho(resultado.getText(), modelo);
    if (conferida.erro) aoErrar(conferida.erro);
    else aoLer(conferida);
  });
}

export const ESPERA_DO_CODIGO = 10_000; // sem ler até aqui, a tela oferece os outros jeitos
const outroJeito = (modelo: string) =>
  modelo === '55' ? 'Tire uma foto da DANFE, envie o arquivo da nota ou digite os 44 números.' : 'Digite os 44 números da chave.';

// O leitor pronto para a tela: vídeo, lanterna quando o aparelho deixa e o aviso de dígito errado ou de chave
// em outra Nota. Só na web (o app sai por build:web). Para de ler na primeira chave boa e quando a pessoa sai da
// tela. Com `modelo` e `conferir`, lê o CT-e ou o MDF-e da transportadora (#86).
export function LeitorDaDanfe({ aoLer, nota, estilo, modelo = '55', conferir }: {
  aoLer: (c: Conferencia) => void; nota?: string; estilo?: TextStyle; modelo?: string; conferir?: (chave: string) => Promise<Conferencia>;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const chamarDeVolta = useRef(aoLer); // a tela recria aoLer a cada render; a câmera não reabre por isso
  useEffect(() => {
    chamarDeVolta.current = aoLer;
  });
  const [controles, setControles] = useState<IScannerControls>();
  const [lanterna, setLanterna] = useState(false);
  const [erro, setErro] = useState<string>();

  useFocusEffect(useCallback(() => {
    let ativo: IScannerControls | undefined;
    let lido = false;
    let saiu = false;
    const relogio = setTimeout(() => setErro(`Não deu para ler o código até agora. ${outroJeito(modelo)}`), ESPERA_DO_CODIGO);
    const ler = async (c: Conferencia) => {
      if (lido) return;
      lido = true;
      clearTimeout(relogio);
      ativo?.stop();
      const conferida = await (conferir ?? ((chave: string) => conferirChave(chave, nota)))(c.chave).catch((e) => ({ ...c, erro: porque(e) }));
      if (conferida.erro) setErro(conferida.erro);
      else chamarDeVolta.current(conferida);
    };
    lerDaCamera(video.current as HTMLVideoElement, ler, setErro, modelo)
      .then((c) => {
        if (saiu || lido) return c.stop(); // a câmera abriu depois de a pessoa sair
        ativo = c;
        setControles(c);
      })
      .catch(() => {
        clearTimeout(relogio);
        setErro(`Não conseguimos abrir a câmera. ${outroJeito(modelo)}`);
      });
    return () => {
      saiu = true;
      clearTimeout(relogio);
      ativo?.stop();
    };
  }, [nota, modelo]));

  return (
    <View>
      <video ref={video} muted playsInline style={{ width: '100%', borderRadius: raio.placa, marginTop: 8 }} />
      {controles?.switchTorch && (
        <Pressable
          accessibilityRole="button"
          onPress={() => controles.switchTorch?.(!lanterna).then(() => setLanterna(!lanterna))}
          style={{ minHeight: alvo.minimo, justifyContent: 'center' }}
        >
          <Text style={[estilo, { color: cor.acao, fontWeight: '700', textDecorationLine: 'underline' }]}>{lanterna ? 'Desligar a lanterna' : 'Ligar a lanterna'}</Text>
        </Pressable>
      )}
      {erro && (
        <Text accessibilityRole="alert" style={[estilo, { color: cor.erro, fontWeight: '700' }]}>
          {erro}
        </Text>
      )}
    </View>
  );
}
