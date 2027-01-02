import { execFileSync } from 'node:child_process';
import { createHmac } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { basename, resolve } from 'node:path';

import { expect, request, test as base, type BrowserContext, type Cookie, type Page } from '@playwright/test';

import { CRU } from '../numero-cru';

const RAIZ = resolve(__dirname, '../..');
// O mesmo nome que o dev/wt dá ao site da demonstração.
export const SITE = `demo-${basename(RAIZ).replace(/[^a-z0-9]/g, '-')}.localhost`;
export const BASE = `http://${SITE}:${process.env.E2E_PORTA ?? '8102'}`;
const ADMIN_SENHA = process.env.ROTA_ADMIN_PASSWORD ?? 'admin'; // a mesma do dev/wt, fictícia e só local

type Pessoa = { cpf: string; email: string; nome: string };
type Logins = {
  pessoas: Record<string, Pessoa>;
  cnpjs: Record<string, string>;
  pin: string;
  senha_desk: string;
  admin_cnta: string;
  segredo_otp: string;
  contador: string;
  operadora: string;
  motorista: { cpf: string; email: string };
  novos: Record<'tac' | NovoComA1, { cpf: string; email: string; cnpj: string; razao_social: string }> & { cpf: { cpf: string; email: string }; produtor: { cpf: string; email: string; cnpj: null; razao_social: string } };
};

const doSeed = (funcao: string, kwargs = {}) =>
  JSON.parse(
    execFileSync(resolve(RAIZ, 'dev/wt'), ['bench', 'execute', `rota.emissor.demonstracao.${funcao}`, '--kwargs', JSON.stringify(kwargs)], { env: { ...process.env, ROTA_SITE: SITE }, encoding: 'utf8' })
      .trim()
      .split('\n')
      .pop() || 'null', // sem retorno, o bench execute não imprime nada
  );

let cache: Logins | undefined;
// As constantes do seed (rota/emissor/demonstracao.py), lidas do próprio site: nada copiado aqui.
export function logins(): Logins {
  cache ??= doSeed('logins');
  return cache!;
}

/** O A1 fictício de quem se cadastra do zero, gerado pelo seed. */
type NovoComA1 = 'empresa' | 'direto' | 'transportadora' | 'mei' | 'dono';
export const a1DoNovo = (qual: 'tac' | 'produtor' | NovoComA1): { pfx: string; senha: string } => doSeed('a1_do_novo', { qual });

/** Escolhe o arquivo no seletor do app (o input de arquivo da web). */
export async function escolherArquivo(page: Page, botao: string, nome: string, base64: string) {
  const [seletor] = await Promise.all([page.waitForEvent('filechooser'), page.getByRole('button', { name: botao }).click()]);
  await seletor.setFiles({ name: nome, mimeType: 'application/octet-stream', buffer: Buffer.from(base64, 'base64') });
}
/** O arquivo de chaves que o PES (Simulado) dá ao autônomo "Não confere" quando ele refaz o vínculo lá. */
export const refazerNoPes = (): { arquivo: string } => doSeed('refazer_no_pes');

/** Com a CNTA fechada: uma Nota pronta de quem só tem CPF e as chaves que a Nota Fiscal Fácil daria. `false` reabre. */
/** As chaves do CT-e e do MDF-e que a Nota Fiscal Fácil daria a quem emite com este CPF. */
export const chavesDaNff = (cpf: string): [string, string] => doSeed('chaves_da_nff', { cpf });
export const soCpf = (fechada: boolean): { nota: string; cte: string; mdfe: string } => doSeed('so_cpf', { fechada: fechada ? 1 : 0 });

/** Uma Nota pronta de tac_cnpj, contratado pela transportadora só para o trecho final (#57). */
export const umTrecho = (): { nota: string; pendencias: string[] } => doSeed('um_trecho', {});

/** Liga ou desliga o CIOT gerado pelo app (#89). */
export const recusarCte = () => doSeed('recusar_cte');
export const ciotDoApp = (ligado: boolean) => doSeed('ciot', { ativo: ligado ? 1 : 0 });

// Falha o teste se o console tiver erro; e cada tela sai em captura clara e escura.
// O navegador registra no console o pedido que não saiu sem sinal; no teste sem sinal isso é o esperado.
// Não são do app: a falta de rede que o teste provoca e o aviso do WebKit sobre o viewport do Desk (frappe/www/desk.html).
// "Context is stopped" é o WebKit avisando que a página fechou com o cache em uso: a ficha da Nota guardada é a última a
// entrar, e a próxima página guarda de novo (guardadas.test.ts). Disco cheio e cota têm outro texto e continuam falhando.
const IGNORADOS = /ERR_INTERNET_DISCONNECTED|appears to be offline|Viewport argument key "minimal-ui" not recognized|^Cache API operation failed: Context is stopped$/;
const DESLIGADOS = new WeakSet<BrowserContext>();

/** Tira ou devolve o sinal; sem sinal, o WebKit diz só "internal error" a cada pedido que falha. */
export async function semSinal(context: BrowserContext, sem: boolean) {
  if (sem) DESLIGADOS.add(context);
  await context.setOffline(sem);
  if (!sem) DESLIGADOS.delete(context);
}

export async function vigiar(page: Page, erros: string[]) {
  // Nenhum serviço externo: só o site local (o link do Asaas, o PES da SVRS e afins não saem daqui).
  await page.context().route(/^https?:\/\/(?![^/]*localhost[:/])/, (r) => r.abort());
  const semRede = () => DESLIGADOS.has(page.context());
  page.on('console', (m) => m.type() === 'error' && !IGNORADOS.test(m.text()) && !(semRede() && /^Failed to load resource/.test(m.text())) && erros.push(m.text()));
  page.on('pageerror', (e) => erros.push(e.message));
  await page.addInitScript(vigiarNumeros, CRU.map(([nome, regra]) => [nome, regra.source] as [string, string]));
  return page;
}

/** No navegador: a cada mudança da tela do app, um número sem o formato do Brasil vira erro no console, e o teste falha. */
function vigiarNumeros(regras: [string, string][]) {
  const vistos = new Set<string>();
  const conferir = () => {
    if (!location.pathname.startsWith('/emissor') || !document.body) return;
    const lidos = document.body.innerText.split('\n');
    document.querySelectorAll('[aria-label]').forEach((el) => lidos.push(el.getAttribute('aria-label')!));
    document.querySelectorAll('input:not([type=date]):not([type=password]), textarea').forEach((el) => {
      if (!/PIX|e-mail/i.test(el.getAttribute('aria-label') ?? '')) lidos.push((el as HTMLInputElement).value); // a chave PIX fica como no banco
    });
    for (const texto of lidos)
      for (const [nome, regra] of regras)
        if (new RegExp(regra).test(texto) && !vistos.has(nome + texto)) {
          vistos.add(nome + texto);
          console.error(`Número cru na tela (${nome}): ${texto.slice(0, 160)}`);
        }
  };
  let espera = 0;
  new MutationObserver(() => {
    clearTimeout(espera);
    espera = window.setTimeout(conferir, 150);
  }).observe(document, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['aria-label', 'value'] });
}

export const test = base.extend<{ erros: string[]; outraPagina: () => Promise<Page> }>({
  erros: [
    async ({ page }, usar) => {
      const erros: string[] = [];
      await vigiar(page, erros);
      await usar(erros);
      expect(erros, 'erros no console').toEqual([]);
    },
    { auto: true },
  ],
  // Outra pessoa, noutro navegador (contexto novo), com o console vigiado como o da página principal.
  outraPagina: async ({ browser, erros }, usar, info) => {
    const paginas: Page[] = [];
    await usar(async () => {
      const outra = await vigiar(await (await browser.newContext({ ...info.project.use })).newPage(), erros);
      paginas.push(outra);
      return outra;
    });
    // Na falha, o trace só tem a página principal: o texto das outras vai junto ao relatório.
    if (info.status !== info.expectedStatus)
      for (const [i, outra] of paginas.entries()) await info.attach(`outra-pagina-${i + 1}.txt`, { body: await outra.locator('body').innerText().catch(() => '') });
    for (const outra of paginas) await outra.context().close();
  },
});
export { expect };

export async function capturar(page: Page, nome: string) {
  if (process.env.E2E_FOTOS) { // só para olhar as telas, uma largura por rodada (E2E_LARGURA)
    const janela = page.viewportSize()!;
    // A tela rola por dentro, e o fullPage só vê a página: a janela cresce até caber tudo.
    const sobra = await page.evaluate(() => Math.max(0, ...[...document.querySelectorAll('*')].filter((e) => /auto|scroll/.test(getComputedStyle(e).overflowY)).map((e) => e.scrollHeight - e.clientHeight)));
    await page.setViewportSize({ ...janela, height: Math.min(janela.height + sobra, 5000) });
    await page.screenshot({ path: `${process.env.E2E_FOTOS}/${nome}-${janela.width}.png` });
    await page.setViewportSize(janela);
    return;
  }
  const projeto = test.info().project.name;
  for (const tema of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme: tema });
    await page.screenshot({ path: `e2e/capturas/${projeto}/${nome}-${tema === 'light' ? 'claro' : 'escuro'}.png`, fullPage: true });
    // O fundo do app segue o tema do aparelho (src/tema.ts): creme de dia, verde quase preto de noite.
    // O Desk usa o tema escolhido por usuário no Frappe, então de noite ele não é conferido.
    const fundo = await fundoNaBorda(page);
    if (tema === 'light') expect(fundo, `fundo de ${nome} de dia`).toBeGreaterThan(200);
    else if (new URL(page.url()).pathname.startsWith('/emissor')) expect(fundo, `fundo de ${nome} de noite`).toBeLessThan(40);
  }
  await page.emulateMedia({ colorScheme: 'light' });
  if (!new URL(page.url()).pathname.startsWith('/emissor')) return;
  expect(await cortados(page), `texto cortado em ${nome}`).toEqual([]);
  expect(await tortos(page), `pílula ou botão torto em ${nome}`).toEqual([]);
}

/** As pílulas (abas, selos e filtros, de canto redondo) com o texto em mais de uma linha, e os botões com o texto encostando na borda. */
export const tortos = (page: Page) =>
  page.evaluate(() => {
    const linhasDe = (el: Element) => {
      const textos = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      const caixas: DOMRect[][] = [];
      while (textos.nextNode()) {
        if (getComputedStyle(textos.currentNode.parentElement!).textOverflow === 'ellipsis') continue; // cabe no botão com os três pontos; quem confere é o cortados
        const trecho = document.createRange();
        trecho.selectNodeContents(textos.currentNode);
        const rs = [...trecho.getClientRects()].filter((r) => r.width > 1 && r.height > 1);
        if (rs.length) caixas.push(rs);
      }
      return caixas;
    };
    return [...document.querySelectorAll<HTMLElement>('body *')]
      .filter((el) => el.checkVisibility({ visibilityProperty: true, opacityProperty: true }))
      .filter((el) => {
        const pilula = parseFloat(getComputedStyle(el).borderTopLeftRadius) >= 900;
        if (!pilula && !el.matches('[role=button], [role=tab]')) return false;
        const fora = el.getBoundingClientRect();
        const caixas = linhasDe(el);
        const quebrou = pilula && caixas.some((rs) => new Set(rs.map((r) => Math.round(r.top / 6))).size > 1);
        return quebrou || caixas.flat().some((r) => r.left < fora.left - 1 || r.right > fora.right + 1 || r.top < fora.top - 1 || r.bottom > fora.bottom + 1);
      })
      .map((el) => el.textContent!.trim().slice(0, 60));
  });

/** Os textos que saem da tela ou são cortados por uma caixa menor que eles (#77). */
const cortados = (page: Page) =>
  page.evaluate(() => {
    const rola = (el: Element | null): boolean => Boolean(el && (/auto|scroll/.test(getComputedStyle(el).overflowX) && el.scrollWidth > el.clientWidth + 1 || rola(el.parentElement)));
    return [...document.querySelectorAll<HTMLElement>('body *')]
      .filter((el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent!.trim()) && el.checkVisibility({ visibilityProperty: true, opacityProperty: true }))
      .filter((el) => {
        const r = el.getBoundingClientRect();
        if (r.width <= 1 || r.height <= 1 || rola(el.parentElement)) return false; // só para leitor de tela, ou faixa que rola de propósito
        // Os três pontos no nome longo são de propósito, quando o rótulo do botão diz o nome inteiro (menu do computador).
        const inteiro = getComputedStyle(el).textOverflow === 'ellipsis' && el.closest('[aria-label]')?.getAttribute('aria-label')?.includes(el.textContent!.trim());
        const cortado = !inteiro && getComputedStyle(el).overflowX === 'hidden' && el.scrollWidth > el.clientWidth + 1;
        return cortado || r.left < -1 || r.right > document.documentElement.clientWidth + 1;
      })
      .map((el) => el.textContent!.trim().slice(0, 60));
  });

// Luminância (0 a 255) do primeiro fundo não transparente na borda esquerda, no meio da tela.
async function fundoNaBorda(page: Page) {
  return page.evaluate(() => {
    for (let el = document.elementFromPoint(2, innerHeight / 2); el; el = el.parentElement) {
      const m = getComputedStyle(el).backgroundColor.match(/[\d.]+/g)?.map(Number);
      if (m && (m.length < 4 || m[3] > 0)) return (m[0] + m[1] + m[2]) / 3;
    }
    return 255;
  });
}

export async function comoAdministrador() {
  const api = await request.newContext({ baseURL: BASE });
  // Duas entradas da mesma conta no mesmo instante: o banco recusa uma, e ela tenta de novo.
  await expect(async () => expect((await api.post('/api/method/login', { data: { usr: 'Administrator', pwd: ADMIN_SENHA } })).ok()).toBe(true)).toPass({ timeout: 10_000 });
  return api;
}

// O último E-mail Simulado para este endereço, lido pela API como Administrator.
/** O link que o app mandou por e-mail (Nota preparada, convite), lido do E-mail Simulado. */
export async function linkDoEmail(email: string, caminho: string) {
  const api = await comoAdministrador();
  const r = await api.get('/api/resource/E-mail Simulado', {
    params: { filters: JSON.stringify([['destino', '=', email], ['texto', 'like', `%${caminho}%`]]), fields: JSON.stringify(['texto']), order_by: 'creation desc', limit_page_length: '1' },
  });
  const texto: string = (await r.json()).data[0].texto;
  await api.dispose();
  const url = new URL(texto.match(/https?:\/\/[^\s"<]+/g)!.find((u) => u.includes(caminho))!);
  return url.pathname + url.search;
}

async function ultimoEmail(email: string, assunto = '') {
  const api = await comoAdministrador();
  const r = await api.get('/api/resource/E-mail Simulado', {
    params: {
      filters: JSON.stringify([['destino', '=', email], ['assunto', 'like', `${assunto}%`]]),
      fields: JSON.stringify(['name', 'texto']),
      order_by: 'creation desc',
      limit_page_length: '1',
    },
  });
  const ultimo = ((await r.json()).data?.[0] ?? { name: '', texto: '' }) as { name: string; texto: string };
  await api.dispose();
  return ultimo;
}

// Espera o e-mail novo (outro que não o `antes`) e devolve o código de 6 dígitos do texto.
export async function codigoNovo(email: string, antes: string) {
  let texto = '';
  await expect
    .poll(async () => {
      const ultimo = await ultimoEmail(email);
      texto = ultimo.name === antes ? '' : ultimo.texto;
      return texto;
    })
    .toMatch(/\b\d{6}\b/);
  return texto.match(/\b\d{6}\b/)![0];
}

export const emailAntes = async (email: string) => (await ultimoEmail(email)).name;

/** A suíte pede mais de 5 códigos por hora para a mesma pessoa. O limite tem teste no servidor (rota/nucleo/test_entrar.py).
 * O código do convite da Empresa fica: ele vale 7 dias, e quem entra vai usá-lo logo depois. */
async function zerarCodigos(cpf: string) {
  const api = await comoAdministrador();
  const filters = JSON.stringify([['cpf', '=', cpf.replace(/\D/g, '')]]);
  const { data } = await (await api.get('/api/resource/Codigo de Acesso', { params: { filters, fields: '["name","prova"]', limit_page_length: '0' } })).json();
  for (const { name, prova } of data) if (prova !== 'convite') expect((await api.delete(`/api/resource/Codigo de Acesso/${name}`)).ok()).toBe(true);
  await api.dispose();
}

// O login de cada pessoa vale para os outros testes: o app limita os códigos pedidos por hora (rota/nucleo/entrar.py).
const sessoes = new Map<string, Cookie[]>();
/** A próxima entrada destas pessoas passa pela tela Entrar, com código: a sessão guardada acabou ou não serve. */
export const esquecer = (...chaves: string[]) => chaves.forEach((chave) => sessoes.delete(chave));
/** O seed novo derruba a sessão de todo mundo. */
export const esquecerTodos = () => sessoes.clear();

/** Da tela Entrar aberta até o sexto número do código, que já entra. */
export async function passarPeloCodigo(page: Page, p: { cpf: string; email: string }, nova?: { cpf: string; email: string }) {
  // exact: a tela em que a sessão acabou segue montada por baixo, com os campos dela.
  await page.getByLabel('CPF', { exact: true }).fill(p.cpf);
  await zerarCodigos(p.cpf);
  const antes = await emailAntes(p.email);
  if (nova) {
    await page.getByRole('button', { name: 'Criar conta' }).click();
    await page.getByLabel('E-mail', { exact: true }).fill(p.email);
    await page.getByRole('checkbox', { name: 'Li e aceito os Termos de uso' }).click();
  }
  await page.getByRole('button', { name: nova ? 'Receber código' : 'Já tenho conta' }).click();
  await page.getByLabel('Código', { exact: true }).fill(await codigoNovo(p.email, antes));
}

/** Entra com o código do e-mail. Pessoa nova (o CPF ainda sem conta) passa antes pelo passo do e-mail. */
export async function entrarNoApp(page: Page, chave: string, nova?: { cpf: string; email: string }) {
  const p = nova ?? logins().pessoas[chave];
  if (sessoes.has(chave)) {
    await page.context().addCookies(sessoes.get(chave)!);
    await page.goto('/emissor/notas');
    await expect(page.getByRole('heading', { name: 'Notas', exact: true })).toBeVisible();
  } else {
    await page.goto('/emissor/entrar');
    await passarPeloCodigo(page, p, nova);
    await page.waitForURL('**/emissor/inicio'); // o sexto número já entra
    await expect(page.getByRole('link', { name: 'Notas', exact: true })).toBeVisible();
  }
  sessoes.set(chave, await page.context().cookies());
  return p;
}

/** Abre cada tela e espera tudo o que ela pede: nenhuma resposta 4xx ou 5xx e nenhum aviso de que deu errado. */
export async function percorrerTelas(page: Page, telas = ['inicio', 'notas', 'plano', 'eu', 'documentos', 'chamados', 'preparadas', 'empresa', 'nota']) {
  const recusas: string[] = [];
  const anotar = (r: { status(): number; url(): string }) => void (r.status() >= 400 && recusas.push(`${r.status()} ${r.url()}`));
  page.on('response', anotar);
  for (const tela of telas) {
    await page.goto(`/emissor/${tela}`);
    await page.waitForLoadState('networkidle');
    await expect(page.getByText(/Não deu certo|Não conseguimos buscar|Insufficient|Unmatched/), tela).toHaveCount(0);
  }
  page.off('response', anotar);
  expect(recusas).toEqual([]);
}

/** Toca no botão e confere o arquivo que chega à pessoa. O PDF pode vir da cópia do aparelho, sem passar pela rede. */
export async function receberPdf(page: Page, botao: string) {
  // Sem a folha de compartilhar, o app baixa o arquivo.
  await page.evaluate(() => Object.defineProperty(navigator, 'canShare', { configurable: true, value: undefined }));
  const [baixado] = await Promise.all([page.waitForEvent('download', { timeout: 30_000 }), page.getByRole('button', { name: botao }).click()]);
  expect(readFileSync(await baixado.path()).subarray(0, 5).toString()).toBe('%PDF-');
}

/** Responde pelo servidor aos pedidos cuja URL tem a chave de `respostas`, com o `message` dela. Devolve o que lê os
 * pedidos respondidos. Troca o fetch da página: no WebKit, o pedido de uma página com service worker pode não passar
 * pelo `page.route`. */
export async function responder(page: Page, respostas: Record<string, unknown>) {
  await page.addInitScript((respostas) => {
    const original = window.fetch;
    const pedidos: { url: string; corpo: unknown }[] = ((window as any).pedidosRespondidos ??= []);
    window.fetch = (alvo, opcoes) => {
      const url = String(alvo instanceof Request ? alvo.url : alvo);
      const chave = Object.keys(respostas).find((k) => url.includes(k));
      if (!chave) return original(alvo, opcoes);
      pedidos.push({ url, corpo: opcoes?.body });
      return Promise.resolve(Response.json({ message: respostas[chave] }));
    };
  }, respostas);
  return (trecho: string): Promise<any[]> =>
    page.evaluate((t) => (window as any).pedidosRespondidos.filter((p: any) => p.url.includes(t)).map((p: any) => (typeof p.corpo === 'string' ? JSON.parse(p.corpo) : null)), trecho);
}

/** O seed e os outros testes deixam viagens abertas para MG: aqui elas são encerradas, e a próxima sai com a mesma placa.
 * Antes do login: depois dele, o app baixa os PDF da viagem em segundo plano, e encerrar no meio devolve 417. */
export const semViagemAberta = async (page: Page) => {
  // Sai do app enquanto encerra: o Início baixa os PDF para abrir sem sinal, e o do MDF-e que se encerra no meio volta 417 no console.
  const onde = page.url();
  await page.goto('about:blank');
  doSeed('encerrar_viagens', {});
  await responder(page, { 'eventos.mdfe_abertos': [] }); // a de duas coletas segue aberta, para o teste dela, sem o app perguntar aqui
  await page.goto(onde);
  await page.waitForLoadState('networkidle'); // sair com o arquivo da tela ainda baixando cancela o pedido, e o WebKit acusa no console
};

// TOTP (RFC 6238, SHA-1, 6 dígitos, 30 s) do segredo base32 fictício do seed.
function totp(segredo: string) {
  const bits = [...segredo.replace(/=+$/, '')]
    .map((c) => 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(c).toString(2).padStart(5, '0'))
    .join('');
  const chave = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const contador = Buffer.alloc(8);
  contador.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const h = createHmac('sha1', chave).update(contador).digest();
  const o = h[h.length - 1] & 0xf;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

export async function entrarNoDesk(page: Page, email: string) {
  const l = logins();
  const r = await (await page.request.post('/api/method/login', { data: { usr: email, pwd: l.senha_desk } })).json();
  if (r.tmp_id) {
    const resta = 30_000 - (Date.now() % 30_000); // o código que vira entre gerar e conferir é recusado: espera o próximo
    if (resta < 2_000) await new Promise((pronto) => setTimeout(pronto, resta));
    const otp = await page.request.post('/api/method/login', { data: { otp: totp(l.segredo_otp), tmp_id: r.tmp_id } });
    expect(otp.ok()).toBeTruthy();
  }
}

// Passa a emissão para este navegador: com um toque, se a pessoa entrou há menos de 10 minutos; senão, com o código do
// e-mail; e com o PIN do seed, se ela ligou a proteção (o A1 fica no servidor, cifrado).
export async function emitirPorEsteAparelho(page: Page, chave: string, tela = '/emissor/documentos') {
  const p = logins().pessoas[chave];
  await page.goto(tela);
  await zerarCodigos(p.cpf);
  const antes = await emailAntes(p.email);
  const mandar = page.getByRole('button', { name: 'Mandar código ao e-mail' });
  const emitir = page.getByRole('button', { name: 'Emitir por este aparelho' });
  await expect(mandar.or(emitir)).toBeVisible();
  if (await mandar.isVisible()) {
    await mandar.click();
    await page.getByLabel('Código do e-mail').fill(await codigoNovo(p.email, antes));
    if (await page.getByLabel('Seu PIN').isVisible()) await page.getByLabel('Seu PIN').fill(logins().pin);
  }
  await emitir.click();
  await expect(emitir).toHaveCount(0); // registrado: o bloco do aparelho some
}

/** A foto de uma folha escrita, em JPEG. A tremida perde as bordas. No Simulado a leitura devolve sempre a mesma DANFE. */
async function fotoDaFolha(page: Page, tremida: boolean) {
  const base64 = await page.evaluate((tremida) => {
    const folha = (largura: number) => Object.assign(document.createElement('canvas'), { width: largura, height: Math.round(largura * 1.414) });
    const nitida = folha(1500);
    const pincel = nitida.getContext('2d')!;
    pincel.fillStyle = '#fff';
    pincel.fillRect(0, 0, nitida.width, nitida.height);
    pincel.fillStyle = '#000';
    pincel.font = '22px sans-serif';
    for (let y = 40; y < nitida.height; y += 30) pincel.fillText('DANFE FICTICIA 0123456789 '.repeat(5), 20, y);
    let foto = nitida;
    if (tremida) {
      const borrada = folha(250); // encolher e esticar borra igual no Chromium e no WebKit
      borrada.getContext('2d')!.drawImage(nitida, 0, 0, borrada.width, borrada.height);
      foto = folha(1500);
      foto.getContext('2d')!.drawImage(borrada, 0, 0, foto.width, foto.height);
    }
    return foto.toDataURL('image/jpeg', 0.9).split(',')[1];
  }, tremida);
  return { name: 'danfe.jpg', mimeType: 'image/jpeg', buffer: Buffer.from(base64, 'base64') };
}

/** Do Início até o certificado aceito, só com toques. O CNPJ decide se segue como MEI ou como Empresa. */
export async function enviarCertificado(page: Page, qual: 'tac' | NovoComA1) {
  await page.getByRole('link', { name: 'Enviar o certificado' }).click();
  const a1 = a1DoNovo(qual);
  await escolherArquivo(page, 'Escolher o arquivo', 'a1-ficticio.pfx', a1.pfx);
  await page.getByLabel('Senha do certificado').fill(a1.senha);
  await page.getByRole('checkbox', { name: /uso do certificado A1/ }).click();
  await page.getByRole('button', { name: 'Enviar certificado' }).click();
  await expect(page.getByRole('heading', { name: /^(Passo 2 de 3|Dados da Empresa)/ })).toBeVisible({ timeout: 45_000 });
  await expect(page.getByText('Quem dirige?')).toHaveCount(0);
}

/** Na tela Criar nota, manda a foto da DANFE. */
export async function mandarFoto(page: Page, { tremida = false } = {}) {
  const foto = await fotoDaFolha(page, tremida);
  const seletor = page.waitForEvent('filechooser');
  await page.getByText('Escolher uma foto').or(page.getByRole('button', { name: 'Enviar uma foto da DANFE' })).click(); // no celular e no computador
  await (await seletor).setFiles(foto);
}

/** O que a tela ainda pede: os campos vazios e as listas sem escolha, pelo nome. É a conta de quanto a pessoa digita. */
export const pedidos = (page: Page) =>
  page.locator('input:visible, textarea:visible, [role=button][aria-label$=": escolher"]:visible').evaluateAll((campos) =>
    campos.filter((c) => c.tagName === 'DIV' || (!(c as HTMLInputElement).value && !(c as HTMLInputElement).readOnly)).map((c) => c.getAttribute('aria-label')!.replace(': escolher', '')));

/** A foto do documento do caminhão. No Simulado o leitor devolve os mesmos dados para qualquer foto. */
export async function fotografarCaminhao(page: Page) {
  const foto = await fotoDaFolha(page, false);
  const seletor = page.waitForEvent('filechooser');
  await page.getByRole('button', { name: 'Fotografar o documento' }).click();
  await (await seletor).setFiles(foto);
}

/** O que a DANFE fictícia não traz e a primeira Nota pede. */
export const DA_PRIMEIRA_NOTA = {
  'Cidade de origem': 'Goiânia', 'Cidade de destino': 'Uberlândia', 'Valor do frete que você recebe (R$)': '4500',
  'CEP onde carrega': '74000000', 'CEP onde descarrega': '38400000', CIOT: '123456789012', 'CPF ou CNPJ de quem gerou o CIOT': '11222333000181',
  'NCM (nome da carga ou 8 números)': '12019000', Seguradora: 'SEGURADORA FICTICIA', 'CNPJ da seguradora': '55666777000181', 'Número da apólice': '123',
  'Rua do remetente': 'RUA A', 'Número do remetente': '1', 'Bairro do remetente': 'CENTRO', 'Cidade do remetente': 'Goiânia',
  'Nome do destinatário': 'DESTINATARIO FICTICIO', 'CPF ou CNPJ do destinatário': '44555666000181', 'Rua do destinatário': 'RUA B', 'Número do destinatário': '2',
  'Bairro do destinatário': 'CENTRO', 'Cidade do destinatário': 'Uberlândia',
};

/** Preenche um campo. A cidade digitada inteira vira a resposta escolhida, com o estado: "Goiânia (GO)". */
export async function digitar(page: Page, rotulo: string, valor: string) {
  const cidade = /^Cidade/.test(rotulo);
  const escolhida = page.getByRole('button', { name: new RegExp(`^${rotulo}: .*Trocar$`) }).filter({ visible: true });
  if (cidade && (await escolhida.count())) await escolhida.click();
  const campo = page.getByLabel(rotulo, { exact: true }).filter({ visible: true });
  await campo.fill(valor);
  if (!cidade) return;
  await campo.blur();
  await expect(escolhida).toHaveAccessibleName(new RegExp(`: ${valor} \\([A-Z]{2}\\)\\. Trocar$`));
}

/** Da foto da DANFE até a tela de conferência, preenchendo o que ela não traz, como quem usa o app pela primeira vez.
    Devolve os campos que a tela pediu, para a contagem de digitação. */
export async function preencherDaFoto(page: Page, campos: Record<string, string> = DA_PRIMEIRA_NOTA) {
  await page.goto('/emissor/nota');
  return daFotoAoConferir(page, campos);
}

/** O mesmo, para quem já está em Criar nota. */
export async function daFotoAoConferir(page: Page, campos: Record<string, string> = DA_PRIMEIRA_NOTA, jaMandou = false) {
  if (!jaMandou) {
    await mandarFoto(page);
    await page.getByRole('button', { name: 'Continuar', exact: true }).click({ timeout: 30_000 });
  }
  await expect(page.getByRole('heading', { name: 'Falta só isto' })).toBeVisible();
  // A seguradora fictícia não está na lista: abre o CNPJ para digitar.
  const pediu = await pedidos(page);
  const naoAchei = page.getByRole('button', { name: 'Não achei a minha' });
  if (await naoAchei.count()) await naoAchei.click();
  // Cada caminho pede campos diferentes: preenche os que a tela mostra, e o Conferir acusa se algum faltou.
  for (const [rotulo, valor] of Object.entries(campos)) {
    const campo = page.getByLabel(rotulo, { exact: true });
    if (await campo.count()) await digitar(page, rotulo, valor);
  }
  await page.getByRole('button', { name: 'Conferir' }).click();
  return pediu;
}
