const NAO_DEU = 'Não deu certo. Tente de novo.';
const palavras = (texto: string) => new Set(texto.split(' '));
const PORTUGUES = palavras('de da das dos não é para com um uma que ou se seu sua seus suas por você este esta isto na nas nos ao só já mais foi tem sem os e em o pelo pela ainda antes falta faltam recusou nenhum nenhuma desconhecido conta certificado registre nesta mudou peça escolha informe confira tente vencido errado errada');
const INGLES = palavras('the not is are was be been has have cannot can could should must will please you your this that it with without from into and or if when only permission insufficient permitted allowed invalid missing mandatory required failed error found exist exists for of to in on by an');

/** O texto que a pessoa pode ler. O que vem do Frappe ou do navegador, em inglês ou com HTML, vira a frase nossa: só passa
 * o que tem mais sinal de português que de inglês (nenhuma das 2.273 mensagens do servidor do Frappe 16 passa). */
export function emPortugues(texto?: string) {
  if (!texto || /<\/?[a-z][^>]*>/i.test(texto)) return NAO_DEU;
  const lidas = texto.toLowerCase().match(/[a-zà-ú']+/g) ?? [];
  const quantas = (lista: Set<string>) => lidas.filter((p) => lista.has(p)).length;
  return quantas(PORTUGUES) + (texto.match(/[áéíóúâêôãõç]/gi)?.length ?? 0) > quantas(INGLES) ? texto : NAO_DEU;
}

/** O motivo de um erro, para a tela. Toda tela que mostra erro passa por aqui. */
export const porque = (erro: unknown) => emPortugues((erro as Error | undefined)?.message);

/** A recusa do servidor: a nossa vem em `message.erro`; a do frappe.throw, em `_server_messages`. */
export function recusaDoServidor(dados: { message?: { erro?: string }; _server_messages?: string }) {
  let texto = dados.message?.erro;
  try {
    texto ??= JSON.parse(JSON.parse(dados._server_messages ?? '')[0]).message;
  } catch {}
  return new Error(emPortugues(texto));
}
