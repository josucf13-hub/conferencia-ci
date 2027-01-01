// Sobe os rascunhos guardados (#68). Ao reconectar cada um vai por rota.emissor.emissao.salvar com `id_local`, que
// não duplica; só salva a Nota: emitir é o toque da pessoa, assinado pelo aparelho.
import { chamar } from './api';
import { listar, remover } from './rascunho-guardado';
import { porque } from './mensagem';

// aberto: ficou um rascunho que está aberto na tela, com mudança que ainda não foi guardada. semRede: parou porque o
// servidor não respondeu, e vale tentar de novo sozinho.
export type Subida = { subidas: { name: string; [campo: string]: unknown }[]; erro?: string; aberto?: boolean; semRede?: boolean };

const abertos = new Set<string>();
/** Enquanto a pessoa mexe no rascunho, a cópia guardada já é velha e não sobe. Devolve como soltar. */
export const segurar = (id: string) => (abertos.add(id), () => void abertos.delete(id));

// Sem sinal o fetch falha com TypeError; erro do servidor vem como Error com o motivo.
export const semSinal = (erro: unknown): boolean => erro instanceof TypeError;

// Um a um. Sem sinal para na primeira falha e deixa tudo guardado; recusa do servidor também deixa guardado e
// devolve o motivo.
let subindo: Promise<Subida> | undefined;
// Uma subida por vez: duas telas que pedem juntas esperam a mesma.
export const subir = () => (subindo ??= subirTodos().finally(() => (subindo = undefined)));

async function subirTodos(): Promise<Subida> {
  const subidas: Subida['subidas'] = [];
  let aberto: true | undefined;
  for (const { id, corpo } of await listar()) {
    if (abertos.has(id)) {
      aberto = true;
      continue;
    }
    try {
      subidas.push(await chamar('rota.emissor.emissao.salvar', { ...corpo, id_local: id }));
      // Guardado de novo enquanto este subia: o novo fica e sobe na próxima.
      const agora = (await listar()).find((r) => r.id === id);
      if (JSON.stringify(agora?.corpo) === JSON.stringify(corpo)) await remover(id);
    } catch (erro) {
      return semSinal(erro) ? { subidas, aberto, semRede: true } : { subidas, aberto, erro: porque(erro) };
    }
  }
  return { subidas, aberto };
}
