import { recusaDoServidor } from './mensagem';
import { marcarSinal } from './sinal';

// Token CSRF da sessão, que o servidor põe no index.html (rota/web.py). A sessão aberta pelo Desk exige ele em todo POST.
export const comCsrf = (cabecalhos: Record<string, string> = {}) => {
  const csrf = (globalThis as { rota?: { csrf?: string | null } }).rota?.csrf;
  return csrf ? { ...cabecalhos, 'X-Frappe-CSRF-Token': csrf } : cabecalhos;
};

// O fetch do app. Sem internet, o navegador lança um TypeError em inglês ("Failed to fetch"): continua TypeError, que
// é como semSinal (rascunho.ts) reconhece, com um texto que a tela pode mostrar.
export const buscar: typeof fetch = (...pedido) =>
  fetch(...pedido).then((resposta) => {
    // A Nota guardada vem do service worker também sem sinal: ela não prova que o servidor respondeu.
    if (!String(pedido[0]).includes('emissao.ler')) marcarSinal(true);
    return resposta;
  }, (erro) => {
    if (erro instanceof TypeError) marcarSinal(false);
    throw erro instanceof TypeError ? new TypeError('Sem conexão. Confira a internet e tente de novo.') : erro;
  });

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
  throw recusaDoServidor(dados);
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
