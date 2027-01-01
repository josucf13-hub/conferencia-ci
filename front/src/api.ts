import { recusaDoServidor } from './mensagem';
import { marcarSessao, marcarSinal, sessaoDeVolta } from './sinal';

// Token CSRF da sessão, que o servidor põe no index.html (rota/web.py). A sessão aberta pelo Desk exige ele em todo POST.
export const comCsrf = (cabecalhos: Record<string, string> = {}) => {
  const csrf = (globalThis as { rota?: { csrf?: string | null } }).rota?.csrf;
  return csrf ? { ...cabecalhos, 'X-Frappe-CSRF-Token': csrf } : cabecalhos;
};

// O fetch. Sem internet, o navegador lança um TypeError em inglês ("Failed to fetch"): continua TypeError, que
// é como semSinal (rascunho.ts) reconhece, com um texto que a tela pode mostrar.
const pedir: typeof fetch = (...pedido) =>
  fetch(...pedido).then((resposta) => {
    // A Nota guardada vem do service worker também sem sinal: ela não prova que o servidor respondeu.
    if (!String(pedido[0]).includes('emissao.ler')) marcarSinal(true);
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

// Nestas telas é normal não haver sessão, e cada uma já trata a recusa: a abertura, a de entrar e a Nota preparada.
const SEM_LOGIN = /^\/emissor\/?(entrar|preparada)?\/?$/;

// Sem sessão, a leitura espera a pessoa entrar de novo (sessao.tsx mostra o aviso) e é refeita: a tela se completa
// sozinha. A ação para aqui, com o motivo: quem repete é a pessoa.
export const buscar: typeof fetch = async (...pedido) => {
  const resposta = await pedir(...pedido);
  if (!resposta.headers?.get('X-Rota-Sem-Sessao') || SEM_LOGIN.test(globalThis.location?.pathname ?? '')) return resposta;
  const { rota } = globalThis as { rota?: { csrf?: string | null } };
  if (rota) rota.csrf = null; // era da sessão que acabou
  void resposta.text?.(); // sem ler o corpo, o navegador deixa o pedido aberto
  marcarSessao(false);
  if ((pedido[1]?.method ?? 'GET') !== 'GET') throw new SemSessao();
  await sessaoDeVolta();
  return buscar(...pedido);
};

// Chama um método do Frappe na mesma origem (cookie de sessão, ADR 0003). Com `corpo` vai por POST.
// `cabecalhos`: por exemplo a assinatura do aparelho (aparelho.ts), nas ações que a exigem.
export async function chamar(metodo: string, corpo?: Record<string, unknown>, cabecalhos?: Record<string, string>) {
  const resposta = await buscar(`/api/method/${metodo}`, {
    method: corpo ? 'POST' : 'GET',
    headers: comCsrf({ 'Content-Type': 'application/json', Accept: 'application/json', ...cabecalhos }),
    body: corpo ? JSON.stringify(corpo) : undefined,
  });
  const dados = await resposta.json().catch(() => ({}));
  if (dados.message && !dados.message.erro) return dados.message;
  throw Object.assign(recusaDoServidor(dados), { status: resposta.status }); // a fila sem sinal separa o servidor fora da recusa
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
