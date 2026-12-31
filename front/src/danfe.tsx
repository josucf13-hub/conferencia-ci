// Leitura da DANFE (#56): código de barras pela câmera, PDF e sugestão de quem paga. A tela Criar nota usa
// estas peças; o servidor (rota/emissor/danfe.py) confere de novo e sugere. Contrato em pesquisa/danfe.md.
import { buscar, chamar } from './api';
import { Alert, Platform } from 'react-native';

import { escolherArquivo, escolherFoto, esquecerEscolhidos, type Foto } from './arquivo';
import { lerNoAparelho, type Pagina } from './leitor-danfe';
import { semSinal } from './rascunho';

// cUF e AAMM, o CNPJ (alfanumérico desde a NT 2025.001), modelo, série, número, tpEmis, código e dígito.
const CHAVE = /^\d{6}[0-9A-Z]{14}\d{24}$/;

export type Conferencia = { chave: string; erro?: string | null; outra_nota?: string | null; aviso?: string };
export type Sugestao = {
  subcontratacao: boolean;
  toma: '0' | '3' | '4' | null;
  tomador?: { documento: string; nome?: string };
  motivo: string;
};
type Parte = Record<string, string | null | undefined>;
// O que rota.emissor.danfe.ler_pdf devolve (test_danfe.py): os campos para a pessoa conferir.
export type Leitura = {
  chave: string;
  remetente: Parte;
  destinatario: Parte;
  transportador: Parte;
  modalidade?: string | null;
  valor_carga?: number | null;
  peso?: number | null;
  produto?: string | null;
  ncm?: string | null;
  itens: { descricao: string; ncm?: string | null; quantidade: number; valor: number }[];
  origem: 'texto' | 'ocr' | 'aparelho';
  foto?: string; // OCR (#69): vai no salvar da Nota, que apaga a foto
  nao_lidos?: string[]; // #99: o que a leitura da foto deixou vazio por falta de segurança (o servidor diz quais): a pessoa preenche
  fotoLocal?: Foto; // #99: a foto lida no celular, para a pessoa mandar ao servidor ler o que ficou vazio
  conferencia: Conferencia;
  sugestao: Sugestao;
};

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

// `arquivo`: o PDF em base64. Volta com os campos para a pessoa conferir, `conferencia` da chave e `sugestao`.
export const lerPdf = (arquivo: string, nota?: string): Promise<Leitura> => chamar('rota.emissor.danfe.ler_pdf', { arquivo, nota });

// A DANFE escolhida no Início, que Criar nota lê ao abrir (src/nota/comecar.tsx).
export type Ler = (aoEscolher: () => void, guardar?: OpcoesDaFoto['guardar']) => Promise<Leitura | undefined>;
let levada: Ler | undefined;
export const levarDanfe = (ler: Ler) => void (levada = ler);
export function pegarDanfe() {
  const ler = levada;
  levada = undefined;
  return ler;
}

// O seletor de arquivo e a leitura. undefined se a pessoa desistiu.
export const escolherPdf = async () => (await escolherArquivo('application/pdf'))?.base64;
export async function escolherELerPdf(nota?: string, aoEscolher?: () => void) {
  const arquivo = await escolherPdf();
  if (arquivo) aoEscolher?.();
  return arquivo ? lerPdf(arquivo, nota) : undefined;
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

/** As linhas lidas no celular (#99), para o servidor tirar os campos com a mesma leitura da foto enviada. */
export const lerLinhas = (paginas: Pagina[], nota?: string): Promise<Leitura> =>
  chamar('rota.emissor.ocr.ler_linhas', { paginas, ...(nota ? { nota } : {}), ...(Platform.OS === 'android' ? { android: true } : {}) });

// A foto só sai do aparelho se a pessoa mandar: a pergunta aparece antes.
export const perguntarSeEnvia = (motivo: string) =>
  new Promise<boolean>((pronto) =>
    Alert.alert('Enviar a foto para o servidor?', motivo, [
      { text: 'Não enviar', style: 'cancel', onPress: () => pronto(false) },
      { text: 'Enviar a foto', onPress: () => pronto(true) },
    ], { cancelable: false }),
  );

export type OpcoesDaFoto = {
  aoEscolher?: () => void; // chamado quando a pessoa já escolheu o arquivo, para a tela mostrar que está lendo
  guardar?: (paginas: Pagina[]) => Promise<void>; // sem sinal: o que fazer com as linhas lidas
  envia?: (motivo: string) => Promise<boolean>;
};

/** App instalado: o celular lê a foto (Vision, ML Kit) e só as linhas vão ao servidor. Web, e quando o celular não achou
 * a chave e a pessoa deixou: a foto sobe pela URL pré-assinada, e a leitura sai da fila do OCR. */
export async function fotografarELer(nota?: string, opcoes: OpcoesDaFoto = {}, camera = true) {
  const foto = await escolherFoto(true, camera); // a cópia fica para o celular ler; sai no fim
  return foto && lerFoto(foto, nota, opcoes);
}

/** A foto já escolhida, com a cópia mantida (escolherFoto(true)). */
export async function lerFoto(foto: Foto, nota?: string, opcoes: OpcoesDaFoto = {}): Promise<Leitura & { foto?: string }> {
  try {
    opcoes.aoEscolher?.();
    if (!foto.uri) return await enviarFoto(foto, nota); // web
    const paginas = await lerNoAparelho(foto.uri).catch(() => undefined);
    esquecerEscolhidos(); // lida (ou não): a cópia que o seletor deixou sai daqui. A foto segue na memória, para mandar se a pessoa quiser.
    if (paginas) {
      try {
        return { ...(await lerLinhas(paginas, nota)), fotoLocal: foto };
      } catch (erro) {
        if (semSinal(erro)) {
          await opcoes.guardar?.(paginas);
          throw new Error(GUARDADA_SEM_SINAL);
        }
      }
    }
    if (!(await (opcoes.envia ?? perguntarSeEnvia)(NAO_LEU_NO_CELULAR))) throw new Error(NAO_ENVIADA);
    return await enviarFoto(foto, nota);
  } finally {
    esquecerEscolhidos();
  }
}

/** A foto sobe para o servidor ler. Volta com `foto`, que vai no salvar da Nota para o servidor apagá-la. */
export async function enviarFoto(foto: Foto, nota?: string): Promise<Leitura & { foto: string }> {
  try {
    const envio = await chamar('rota.emissor.ocr.pedir_envio', { tipo: foto.tipo });
    const mandar = (url: string, init?: RequestInit) => fetch(url, init); // é outro endereço: sem o token, o papel e o cookie do app
    const subiu = await buscar(envio.url, { method: envio.metodo, headers: envio.cabecalhos, body: foto.corpo, credentials: 'omit' }, mandar);
    if (!subiu.ok) throw new Error('Não conseguimos enviar a foto. Tente de novo.');
    // Quando o OCR não leu, a resposta traz `erro` e o chamar lança a mensagem.
    let lida = await chamar('rota.emissor.ocr.ler', { foto: envio.foto, ...(nota ? { nota } : {}) });
    for (let volta = 0; lida.situacao === 'Na fila'; volta++) {
      if (volta === VOLTAS_OCR) throw new Error('A leitura da foto está demorando. Tente de novo ou leia o código de barras.');
      await new Promise((pronto) => setTimeout(pronto, ESPERA_OCR));
      lida = await chamar(`rota.emissor.ocr.resultado?foto=${encodeURIComponent(envio.foto)}${nota ? `&nota=${encodeURIComponent(nota)}` : ''}`);
    }
    return lida;
  } catch (erro) {
    throw foto.uri && semSinal(erro) ? new Error(SEM_LEITURA) : erro;
  }
}

export const sugerirQuemPaga = (modalidade?: string, transportador_documento?: string, transportador_nome?: string): Promise<Sugestao> =>
  chamar('rota.emissor.danfe.sugerir_quem_paga', { modalidade, transportador_documento, transportador_nome });
