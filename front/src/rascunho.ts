// Sobe o que ficou guardado sem sinal (#68, #100), um a um, ao reconectar e a cada tela nova. O servidor não duplica:
// cada item vai com o `id_local` gerado aqui. São de dois tipos, na mesma loja cifrada (rascunho-guardado.ts):
// - registro da Viagem (tem `metodo`): vai primeiro, na ordem em que foi feito, porque a saída depende da chegada;
// - rascunho da Nota: só salva; emitir é o toque da pessoa, assinado pelo aparelho.
import { chamar, SemSessao } from './api';
import { CABECALHO, papelDaTela } from './papel';
import { guardar, listar, remover, type Rascunho } from './rascunho-guardado';
import { porque } from './mensagem';

export type Marca = { relogio: number; corrido: number; execucao: string };
export type Recusaram = 'Total' | 'Parcial'; // #111
export type Ocorrido = { viagem: string; tipo: string; descricao: string; parada?: string; recusaram?: Recusaram; boletim?: string; foto?: string; foto_hash?: string; posicao: unknown };
export type RegistroGuardado = {
  registro: Marca;
  ancora?: Marca & { servidor: string };
} & (
  | { metodo: 'rota.frete.viagem.registrar'; corpo: { viagem: string; parada: string; tipo: 'Chegada' | 'Saída' | 'Canhoto'; foto: string; foto_hash: string; posicao: unknown; nome?: string; cpf_inicio?: string } }
  | { metodo: 'rota.frete.pagamento.marcar'; corpo: { frete: string; parcela: string; recebi: 0 | 1; no_prazo: 0 | 1; valor?: number } } // Recebi ou Não recebi (#104)
  | { metodo: 'rota.frete.fiscalizacao.abriu'; corpo: { viagem: string } } // o Motorista abriu o DACTE
  | { metodo: 'rota.frete.viagem.iniciar_trajeto'; corpo: { viagem: string } } // sem sinal, sobe na ordem, antes da chegada à entrega (#101)
  | { metodo: 'rota.frete.ocorrencia.abrir'; corpo: Ocorrido } // a que para a Viagem sobe antes do que veio depois (#109)
  | { metodo: 'rota.frete.ocorrencia.retomar'; corpo: { viagem: string } }
);
// aberto: ficou um rascunho que está aberto na tela, com mudança que ainda não foi guardada. semRede: parou porque o
// servidor não respondeu, e vale tentar de novo sozinho.
export type Subida = { subidas: { name: string; [campo: string]: unknown }[]; erro?: string; recusado?: string; aberto?: boolean; semRede?: boolean };

const abertos = new Set<string>();
/** Enquanto a pessoa mexe no rascunho, a cópia guardada já é velha e não sobe. Devolve como soltar. */
export const segurar = (id: string) => (abertos.add(id), () => void abertos.delete(id));

// O que se digita numa Nota que já está na conta também fica no armazém, com o id da Nota, e volta só quando ela reabre:
// não sobe sozinho nem aparece como rascunho sem sinal.
export const listarNovos = async (): Promise<Rascunho[]> => (await listar()).filter((r) => !r.corpo.nota);
export const lerDaNota = async (nota: string) => (await listar()).find((r) => r.corpo.nota === nota);

// Sem sinal o fetch falha com TypeError; erro do servidor vem como Error com o motivo.
export const semSinal = (erro: unknown): boolean => erro instanceof TypeError;

// A sessão que acabou, o limite por hora e o servidor fora passam sozinhos: o item espera, e a tela não oferece apagar o que
// pode ser a única prova da hora e da foto.
const passaSozinho = (erro: unknown) => {
  const { status = 0 } = erro as { status?: number };
  return erro instanceof SemSessao || status === 401 || status === 429 || status >= 500;
};

// O relógio do aparelho, que a pessoa pode mudar, e o que só anda para a frente, que recomeça quando o app reabre.
// Quem faz a conta da hora é o servidor (rota/frete/hora.py).
const EXECUCAO = `${Date.now()}-${Math.random()}`;
export const marca = (): Marca => ({ relogio: Date.now(), corrido: performance.now(), execucao: EXECUCAO });

export const doRegistro = ({ corpo }: Rascunho) => (corpo.metodo ? (corpo as unknown as RegistroGuardado) : undefined);

/** O que espera o sinal, sem a cópia da Viagem que abre a tela sem rede (viagem.ts). */
export async function pendentes() {
  const ordem = (r: Rascunho) => doRegistro(r)?.registro.relogio ?? Number.MAX_SAFE_INTEGER;
  return (await listarNovos()).filter(({ corpo }) => !corpo.copia && !corpo.sugerir_para).sort((a, b) => ordem(a) - ordem(b));
}

/** Só os rascunhos de Nota, para o Início: o registro da Viagem espera o sinal, mas não é uma Nota por preencher. */
export const rascunhosDaNota = async () => (await pendentes()).filter((r) => !doRegistro(r));

// Uma subida por vez, e cada uma relê o que falta: o aviso do topo e a tela aberta sobem ao mesmo tempo, e o que já
// foi não vai de novo.
let vez: Promise<unknown> = Promise.resolve();
export function subir(): Promise<Subida> {
  const minha = vez.then(subirTudo);
  vez = minha.catch(() => {});
  return minha;
}

// Só estes tentam de novo sozinhos: o 500 pode ser do próprio item e o 429 dura até uma hora, e a foto subiria à toa a cada minuto.
const servidorFora = (erro: unknown) => [502, 503, 504].includes((erro as { status?: number }).status ?? 0);

const OUTRO_PAPEL = 'O que você guardou sem sinal é de outro papel seu. Troque de papel para enviar.';

// Sem sinal para na primeira falha e deixa tudo guardado. A recusa do servidor também deixa guardado e devolve o
// motivo e qual foi, mas não prende os outros.
async function subirTudo(): Promise<Subida> {
  const saida: Subida = { subidas: [] };
  for (const item of await pendentes()) {
    const { id, corpo: { papel, linhas_danfe: linhas, ...corpo } } = item;
    if (abertos.has(id)) {
      saida.aberto = true;
      continue;
    }
    // O que foi feito em outro papel (#122) espera a pessoa voltar a ele.
    if (papel && papelDaTela() && papel !== papelDaTela()) {
      saida.erro ??= OUTRO_PAPEL;
      continue;
    }
    const noPapel = papel ? { [CABECALHO]: String(papel) } : undefined;
    const registro = doRegistro(item);
    try {
      if (registro) {
        const { metodo, ancora } = registro;
        await chamar(metodo, { ...registro.corpo, id_local: id, relogios: { registro: registro.registro, ancora, envio: marca() } }, noPapel);
      } else {
        const nota = await chamar('rota.emissor.emissao.salvar', { ...corpo, id_local: id }, noPapel);
        saida.subidas.push(nota);
        // A foto lida sem sinal (#99): as linhas esperam a Nota abrir, para sugerir os campos e a pessoa conferir.
        if (linhas) await guardar(`danfe-${nota.name}`, { sugerir_para: nota.name, linhas_danfe: linhas });
      }
      // Guardado de novo enquanto este subia: o novo fica e sobe na próxima.
      const agora = (await listar()).find((r) => r.id === id);
      if (JSON.stringify(agora?.corpo) === JSON.stringify(item.corpo)) await remover(id);
    } catch (erro) {
      if (semSinal(erro)) return { ...saida, semRede: true };
      if (servidorFora(erro)) saida.semRede = true;
      if (!saida.erro) Object.assign(saida, { erro: porque(erro), ...(!passaSozinho(erro) && { recusado: id }) });
    }
  }
  return saida;
}
