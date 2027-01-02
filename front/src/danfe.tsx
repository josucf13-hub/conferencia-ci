// Leitura da DANFE (#56): código de barras pela câmera, arquivo, foto e sugestão de quem paga. A tela Criar nota usa
// estas peças; o servidor (rota/emissor/danfe.py) confere de novo e sugere. Contrato em pesquisa/danfe.md.
import { Alert, Platform } from 'react-native';

import { buscar, chamar } from './api';
import { escolherArquivo as escolherNoAparelho, escolherFoto, esquecerEscolhidos, type Foto } from './arquivo';
import { prepararFoto } from './imagem';
import { lerNoAparelho, type Pagina } from './leitor-danfe';
import { semSinal } from './rascunho';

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
  origem: 'xml' | 'texto' | 'ocr' | 'aparelho';
  foto?: string; // OCR (#69): vai no salvar da Nota, que apaga a foto
  nao_lidos?: string[]; // #99: o que a leitura da foto deixou vazio por falta de segurança (o servidor diz quais): a pessoa preenche
  fotoLocal?: Foto; // #99: a foto lida no celular, para a pessoa mandar ao servidor ler o que ficou vazio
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
export type Ler = (aoEscolher: (foto?: Foto) => Promise<void>, chave?: string, guardar?: OpcoesDaFoto['guardar']) => Promise<Lido | undefined>;
let levada: Ler | undefined;
export const levarDanfe = (ler: Ler) => void (levada = ler);
export function pegarDanfe() {
  const ler = levada;
  levada = undefined;
  return ler;
}

const ARQUIVO_DA_NOTA = ['application/pdf', 'text/xml', 'application/xml', '.xml']; // o servidor olha o conteúdo, não o nome

// O seletor de arquivo e a leitura. undefined se a pessoa desistiu.
export const escolherArquivo = async () => (await escolherNoAparelho(ARQUIVO_DA_NOTA))?.base64;
export async function escolherELerArquivo(nota?: string, aoEscolher?: () => void | Promise<void>, chave?: string) {
  const arquivo = await escolherArquivo();
  if (arquivo) await aoEscolher?.();
  return arquivo ? lerArquivo(arquivo, nota, chave) : undefined;
}

// Foto da DANFE (#69): sobe direto para o Object Storage pela URL pré-assinada (sem o cookie do app), o OCR
// roda na fila e a tela pergunta até sair. Volta com `foto`, que vai no salvar da Nota para o servidor apagá-la.
export const ESPERA_OCR = 1500;
const VOLTAS_OCR = 120; // uns 3 minutos

export const NAO_LEU_NO_CELULAR =
  'Não achamos a chave da NF-e lendo a foto no celular. Podemos enviar a foto para o servidor ler: ela sai do celular, fica guardada até 24 horas só para a leitura e é apagada depois.';
export const GUARDADA_SEM_SINAL = 'Sem sinal: guardamos a leitura da foto neste aparelho. Os campos aparecem quando o sinal voltar, e você confere. Pode seguir preenchendo à mão.';
const SEM_LEITURA = 'Sem sinal e sem leitura no celular. Tire outra foto, de mais perto e com a DANFE inteira, ou digite a chave quando o sinal voltar.';
const NAO_ENVIADA = 'Você escolheu não enviar a foto. Tire outra, de mais perto e com a DANFE inteira, ou mande de outro jeito.';

/** As linhas lidas no celular (#99), para o servidor tirar os campos com a mesma leitura da foto enviada. `chave`: a do
 *  código de barras, já lida. */
export const lerLinhas = async (paginas: Pagina[], nota?: string, chave?: string): Promise<Lido> => {
  const pedido = { paginas, ...(nota ? { nota } : {}), ...(Platform.OS === 'android' ? { android: true } : {}) };
  const ler = (com: object) => chamar('rota.emissor.ocr.ler_linhas', { ...pedido, ...com });
  const lida = await ler(chave ? { chave } : {});
  return lida.duvida ? { duvida: lida.duvida, com: (certa) => ler({ chave: certa, conferida: true }) } : lida;
};

// A foto só sai do aparelho se a pessoa mandar: a pergunta aparece antes.
export const perguntarSeEnvia = (motivo: string) =>
  new Promise<boolean>((pronto) =>
    Alert.alert('Enviar a foto para o servidor?', motivo, [
      { text: 'Não enviar', style: 'cancel', onPress: () => pronto(false) },
      { text: 'Enviar a foto', onPress: () => pronto(true) },
    ], { cancelable: false }),
  );

export type OpcoesDaFoto = {
  aoEscolher?: (foto?: Foto) => void | Promise<void>; // chamado quando a pessoa já escolheu o arquivo, para a tela mostrar que está lendo
  guardar?: (paginas: Pagina[]) => Promise<void>; // sem sinal: o que fazer com as linhas lidas
  envia?: (motivo: string) => Promise<boolean>;
};

/** A foto pronta que não chegou, com o servidor do app respondendo: `deNovo` manda a mesma. */
export class NaoSubiu extends Error {
  constructor(readonly deNovo: () => Promise<Lido>, readonly foto: Foto) {
    super('A foto não subiu. Tente de novo, leia o código de barras ou digite os 44 números.');
  }
}

/** App instalado: o celular lê a foto (Vision, ML Kit) e só as linhas vão ao servidor. Web, e quando o celular não achou
 * a chave e a pessoa deixou: a foto sobe pela URL pré-assinada, e a leitura sai da fila do OCR. */
export async function fotografarELer(nota?: string, opcoes: OpcoesDaFoto = {}, camera = true, chave?: string) {
  const foto = await escolherFoto(true, camera); // a cópia fica para o celular ler; sai no fim
  return foto && lerFoto(foto, nota, opcoes, chave);
}

/** A foto já escolhida, com a cópia mantida (escolherFoto(true)). `chave`: a do código de barras, já lida. */
export async function lerFoto(foto: Foto, nota?: string, opcoes: OpcoesDaFoto = {}, chave?: string): Promise<Lido> {
  try {
    await opcoes.aoEscolher?.(foto);
    if (!foto.uri) { // web
      const { corpo, chave: daFoto } = await prepararFoto(foto.corpo as Blob);
      return await enviarFoto({ tipo: corpo.type, corpo }, nota, chave ?? daFoto);
    }
    const paginas = await lerNoAparelho(foto.uri).catch(() => undefined);
    esquecerEscolhidos(); // lida (ou não): a cópia que o seletor deixou sai daqui. A foto segue na memória, para mandar se a pessoa quiser.
    if (paginas) {
      try {
        const lida = await lerLinhas(paginas, nota, chave);
        return 'duvida' in lida ? lida : { ...lida, fotoLocal: foto };
      } catch (erro) {
        if (semSinal(erro)) {
          if (!opcoes.guardar) throw erro; // só a primeira entrega guarda a leitura: nas outras, a tela diz que falta sinal
          await opcoes.guardar(paginas);
          throw new Error(GUARDADA_SEM_SINAL);
        }
      }
    }
    if (!(await (opcoes.envia ?? perguntarSeEnvia)(NAO_LEU_NO_CELULAR))) throw new Error(NAO_ENVIADA);
    return await enviarFoto(foto, nota, chave);
  } finally {
    esquecerEscolhidos();
  }
}

/** Sobe a foto e devolve o nome dela no servidor; undefined se ela não chegou. */
export async function subirFoto(foto: Foto): Promise<string | undefined> {
  const envio = await chamar('rota.emissor.ocr.pedir_envio', { tipo: foto.tipo });
  // Sem o `buscar`: este endereço não é do app (nada de token, papel e cookie), e a queda dele não quer dizer que falta sinal.
  const subiu = await fetch(envio.url, { method: envio.metodo, headers: envio.cabecalhos, body: foto.corpo, credentials: 'omit' }).catch(() => null);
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

/** A foto sobe para o servidor ler. Volta com `foto`, que vai no salvar da Nota para o servidor apagá-la. */
export async function enviarFoto(foto: Foto, nota?: string, chave?: string): Promise<Lido> {
  try {
    const subiu = await subirFoto(foto);
    if (!subiu) throw new NaoSubiu(() => enviarFoto(foto, nota, chave), foto);
    const pedido = { foto: subiu, ...(nota ? { nota } : {}), ...(chave ? { chave } : {}) };
    const lida = await esperarLeitura('rota.emissor.ocr', pedido);
    if (lida.duvida) return { duvida: lida.duvida, com: (certa) => chamar(`rota.emissor.ocr.resultado?${new URLSearchParams({ ...pedido, chave: certa, conferida: '1' })}`) };
    return lida;
  } catch (erro) {
    throw foto.uri && semSinal(erro) ? new Error(SEM_LEITURA) : erro;
  }
}

export const sugerirQuemPaga = (modalidade?: string, transportador_documento?: string, transportador_nome?: string): Promise<Sugestao> =>
  chamar('rota.emissor.danfe.sugerir_quem_paga', { modalidade, transportador_documento, transportador_nome });
