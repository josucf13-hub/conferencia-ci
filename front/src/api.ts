import { recusaDoServidor } from './mensagem';
import { pedir, sessaoPerdida } from './servidor';
import { marcarSessao, marcarSinal, sessaoDeVolta } from './sinal';

// O pedido ao servidor do app (servidor.ts na web, servidor.native.ts no app instalado); com `enviar`, a outro endereço.
// Sem internet, o navegador lança um TypeError em inglês ("Failed to fetch"): continua TypeError, que é como semSinal
// (rascunho.ts) reconhece, com um texto que a tela pode mostrar.
const umaVez = (url: string, init?: RequestInit, enviar: (url: string, init?: RequestInit) => Promise<Response> = pedir) =>
  enviar(url, init).then((resposta) => {
    // A Nota guardada vem do service worker também sem sinal: ela não prova que o servidor respondeu.
    if (!url.includes('emissao.ler')) marcarSinal(true);
    return resposta;
  }, (erro) => {
    if (erro instanceof TypeError) marcarSinal(false);
    throw erro instanceof TypeError ? new TypeError('Sem conexão. Confira a internet e tente de novo.') : erro;
  });

/** A sessão deste aparelho acabou: não é falta de sinal nem falta de permissão. */
export class SemSessao extends Error {
  constructor() {
    super('Você saiu deste aparelho. Entre de novo para continuar.');
  }
}

// Sem sessão, a leitura espera a pessoa entrar de novo (sessao.tsx mostra o aviso) e é refeita: a tela se completa
// sozinha. A ação para aqui, com o motivo: quem repete é a pessoa.
export async function buscar(...pedido: Parameters<typeof umaVez>): Promise<Response> {
  const resposta = await umaVez(...pedido);
  if (!sessaoPerdida(resposta)) return resposta;
  void resposta.text?.(); // sem ler o corpo, o navegador deixa o pedido aberto
  marcarSessao(false);
  if ((pedido[1]?.method ?? 'GET') !== 'GET') throw new SemSessao();
  await sessaoDeVolta();
  return buscar(...pedido);
}

// Chama um método do Frappe. Com `corpo` vai por POST.
// `cabecalhos`: por exemplo a assinatura do aparelho (aparelho.ts), nas ações que a exigem.
export async function chamar(metodo: string, corpo?: Record<string, unknown>, cabecalhos?: Record<string, string>) {
  const resposta = await buscar(`/api/method/${metodo}`, {
    method: corpo ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json', ...cabecalhos },
    body: corpo ? JSON.stringify(corpo) : undefined,
  });
  const dados = await resposta.json().catch(() => ({}));
  if (dados.message && !dados.message.erro) return dados.message;
  // `status`: com o servidor fora do ar, a cópia guardada no aparelho serve (guardadas.native.ts).
  throw Object.assign(recusaDoServidor(dados), { status: resposta.status });
}

// O que abre o A1 do Emitente roda no worker (ADR 0007): o servidor devolve `pedido`, e a tela relê a resposta,
// como relê a Nota enquanto ela está Emitindo. A recusa do worker chega como erro, igual à da requisição.
export async function naFila(metodo: string, corpo?: Record<string, unknown>, cabecalhos?: Record<string, string>) {
  const { pedido } = await chamar(metodo, corpo, cabecalhos);
  for (;;) {
    const resposta = await chamar(`rota.emissor.fila.resposta?pedido=${encodeURIComponent(pedido)}`);
    if (!resposta.pendente) return resposta.resultado;
    await new Promise((pronto) => setTimeout(pronto, 2000));
  }
}
