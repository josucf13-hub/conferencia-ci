// A ligação do app instalado com o servidor (#99): endereço fixo no build (EXPO_PUBLIC_SERVIDOR), login por OAuth 2
// com PKCE no navegador do celular (ADR 0003, rota/nucleo/app_nativo.py) e o token no cofre do sistema.
import Constants from 'expo-constants';
import * as Crypto from 'expo-crypto';
import { Directory, File, Paths } from 'expo-file-system';
import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { Platform } from 'react-native';
import * as WebBrowser from 'expo-web-browser';

import { apagarNotas, limparAbertos } from './cifrado';
import { apagar, gravar, ler } from './cofre';
import { mudarPapel, noPapel, papelDaTela } from './papel';

const SERVIDOR = process.env.EXPO_PUBLIC_SERVIDOR ?? '';
export const ORIGEM = SERVIDOR; // as páginas públicas das lojas (#126) abrem no navegador do celular
const OAUTH = '/api/method/frappe.integrations.oauth2';
// O instalador da Nota, só com a emissão (#126, app.config.js). Cada app tem o próprio cliente e a própria volta: é
// pelo cliente do token que o servidor sabe de qual app é a chave que emite.
export const SO_NOTA = process.env.EXPO_PUBLIC_APP === 'nota';
const CLIENTE = SO_NOTA
  ? { client_id: 'bom-trecho-nota-app', redirect_uri: 'bomtrechonota://entrar' }
  : { client_id: 'bom-trecho-app', redirect_uri: 'bomtrecho://entrar' };
// Vira a descrição do Aparelho no Desk. Sem acento: o fetch do Expo no Android recusa cabeçalho que não é ASCII.
const NOME = (Constants.expoConfig?.name ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '');
const NAVEGADOR = `${NOME} ${Constants.expoConfig?.version} (${Platform.OS} ${Platform.Version})`;
const NAO_DEU = 'Não deu certo. Tente de novo.';
const TERMINOU = 'Sua sessão terminou. Entre de novo.';

type Sessao = { acesso: string; renovacao: string; vence: number };

export const novoId = () => Crypto.randomUUID();

// O fetch do Expo falha com FetchError; as telas reconhecem "sem sinal" pelo TypeError do padrão (rascunho.ts).
// Sem cookie: quem diz quem é a pessoa é o token.
const naRede = (url: string, init: RequestInit = {}, sessao?: Sessao | null) =>
  fetch(SERVIDOR + url, {
    ...init,
    credentials: 'omit',
    headers: {
      ...(init.headers as Record<string, string>),
      'User-Agent': NAVEGADOR,
      ...(sessao ? { Authorization: `Bearer ${sessao.acesso}` } : {}),
    },
  }).catch(({ message }: Error) => {
    throw new TypeError(message);
  });

let lida: Promise<Sessao | null> | undefined;
const sessaoAtual = () => (lida ??= ler('sessao').then((texto) => (texto ? JSON.parse(texto) : null)));

export const logado = async () => !!(await sessaoAtual());

export async function esquecerSessao() {
  apagarNotas(); // antes de qualquer espera: nada do que ainda está a caminho volta (guardadas.native.ts)
  lida = Promise.resolve(null);
  mudarPapel();
  await Promise.all([apagar('sessao'), apagar('papel')]);
  const dacte = new File(Paths.document, 'rascunhos', 'dacte'); // mostra o valor do frete (dacte-guardado.ts)
  if (dacte.exists) dacte.delete();
}

// Troca o código do login ou a renovação por um token novo. null se o servidor recusou; sem sinal ou com o
// servidor fora, lança, e a sessão guardada continua. `antes` roda antes de a nova valer: se lançar, ela não vale.
async function trocar(dados: Record<string, string>, antes?: (nova: Sessao) => Promise<void>): Promise<Sessao | null> {
  const resposta = await naRede(`${OAUTH}.get_token`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded', Accept: 'application/json' },
    body: new URLSearchParams({ ...CLIENTE, ...dados }).toString(),
  });
  if ([400, 401, 404].includes(resposta.status)) return null;
  if (!resposta.ok) throw Object.assign(new Error(NAO_DEU), { status: resposta.status }); // servidor fora não é recusa: o guardado no aparelho fica
  const token = await resposta.json();
  const nova = { acesso: token.access_token, renovacao: token.refresh_token, vence: Date.now() + token.expires_in * 1000 };
  await antes?.(nova);
  await gravar('sessao', JSON.stringify(nova));
  lida = Promise.resolve(nova);
  return nova;
}

const encerrar = (sessao: Sessao) =>
  naRede(`${OAUTH}.revoke_token`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded', Accept: 'application/json' },
    body: new URLSearchParams({ client_id: CLIENTE.client_id, token: sessao.renovacao, token_type_hint: 'refresh_token' }).toString(),
  });

// Sair, em Eu: o acesso deste aparelho é revogado, e com ele as notificações (rota.nucleo.avisos).
export const encerrarSessao = async () => {
  const sessao = await sessaoAtual();
  return sessao ? encerrar(sessao) : new Response();
};

export let irParaEntrar = (_busca = '') => {}; // só navega depois que a primeira tela abriu (usePronto)
let renovando: Promise<Sessao> | undefined; // vários pedidos juntos renovam uma vez só
const renovar = (sessao: Sessao) =>
  (renovando ??= trocar({ grant_type: 'refresh_token', refresh_token: sessao.renovacao })
    .then(async (nova) => {
      if (nova) return nova;
      await esquecerSessao(); // outro aparelho assumiu, a conta foi retomada ou ficou um mês sem uso
      irParaEntrar();
      throw Object.assign(new Error(TERMINOU), { status: 401 });
    })
    .finally(() => {
      renovando = undefined;
    }));

// O papel da tela (#122) fica no cofre: o app aberto de novo pela notificação já sabe em qual está.
export async function pedir(url: string, init: RequestInit = {}) {
  const antes = papelDaTela();
  const resposta = await noPapel(url, init, pedirComSessao);
  if (papelDaTela() !== antes) await gravar('papel', papelDaTela() ?? '');
  return resposta;
}

async function pedirComSessao(url: string, init: RequestInit) {
  let sessao = await sessaoAtual();
  if (sessao && sessao.vence - 60_000 < Date.now()) sessao = await renovar(sessao);
  const resposta = await naRede(url, init, sessao);
  // O token recusado nem chega à ação, então repetir é seguro. O 401 da ação ("Código errado") traz `message`.
  if (resposta.status !== 401 || !sessao || (await resposta.clone().json().catch(() => ({}))).message) return resposta;
  return naRede(url, init, await renovar(sessao));
}

const base64url = (bytes: Uint8Array) =>
  btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

// Abre a tela Entrar no navegador do celular. O verificador fica no cofre: num aparelho com pouca memória, o
// Android fecha o app enquanto a pessoa busca o código no e-mail, e a volta abre o app de novo.
export async function abrirLogin() {
  const verificador = base64url(Crypto.getRandomBytes(32));
  const state = novoId();
  await gravar('login', JSON.stringify({ verificador, state }));
  const resumo = await Crypto.digest(Crypto.CryptoDigestAlgorithm.SHA256, new TextEncoder().encode(verificador));
  const pedido = new URLSearchParams({
    ...CLIENTE, response_type: 'code', scope: 'all', state, code_challenge: base64url(new Uint8Array(resumo)), code_challenge_method: 'S256',
  });
  const volta = await WebBrowser.openAuthSessionAsync(
    `${SERVIDOR}/emissor/entrar?app=${encodeURIComponent(pedido.toString())}`, CLIENTE.redirect_uri,
  );
  if (volta.type !== 'success') return;
  const { code, state: devolvido } = Object.fromEntries(new URL(volta.url).searchParams);
  await concluirLogin(code, devolvido);
}

// A sessão que acaba sozinha deixa aqui o que ainda não subiu, à espera da mesma pessoa. Se quem entrou é outra, sai tudo
// antes de o login valer: nada de uma sobe na conta da outra nem aparece para ela. Na web, é o `assumir` de rascunho-guardado.ts.
async function soDeQuemEntrou(nova: Sessao) {
  const resposta = await naRede('/api/method/rota.nucleo.app_nativo.conta', { headers: { Accept: 'application/json' } }, nova);
  if (!resposta.ok) throw Object.assign(new Error(NAO_DEU), { status: resposta.status });
  const { usuario } = (await resposta.json()).message;
  if ((await ler('dono')) === usuario) return;
  const rascunhos = new Directory(Paths.document, 'rascunhos');
  if (rascunhos.exists) rascunhos.delete();
  await apagar('rascunhos'); // a chave deles
  await gravar('dono', usuario);
}

let concluindo: Promise<void> | undefined; // no Android a volta chega pelo navegador e pelo link, juntos
export const concluirLogin = (code: string, state: string) =>
  (concluindo ??= (async () => {
    const pendente = JSON.parse((await ler('login')) ?? '{}');
    if (!code || pendente.state !== state) return; // já concluído, ou uma volta que este app não pediu
    await apagar('login');
    const antiga = await sessaoAtual();
    if (!(await trocar({ grant_type: 'authorization_code', code, code_verifier: pendente.verificador }, soDeQuemEntrou)))
      throw new Error('O login venceu. Toque em Entrar de novo.');
    apagarNotas(); // podem ser de outra pessoa; as de quem entrou voltam ao abrir a lista
    mudarPapel(); // a primeira leitura diz o de quem entrou
    await apagar('papel');
    // Outra pessoa pode ter entrado neste celular: a sessão de antes acaba, e os avisos dela não chegam mais aqui (#121).
    if (antiga) await encerrar(antiga).catch(() => {});
  })().finally(() => {
    concluindo = undefined;
  }));

// O que a web recebe no index.html (rota/web.py): a marca do Simulado e a entrada do Frete. O app abre com o da
// última vez, para não esperar a rede na estrada, e atualiza quando a resposta chega.
export function usePronto() {
  const [inicio, setInicio] = useState<string>();
  useEffect(() => {
    limparAbertos();
    irParaEntrar = (busca = '') => {
      if (router.canDismiss()) router.dismissAll(); // as telas de baixo ainda mostram os dados de quem saiu
      router.replace(`/entrar${busca}` as '/entrar');
    };
    const usar = (texto: string) => {
      (globalThis as { rota?: unknown }).rota = { ...JSON.parse(texto), papel: papelDaTela(), ...(SO_NOTA && { frete: false }) };
      setInicio(texto);
    };
    const perguntar = async () => {
      const resposta = await naRede('/api/method/rota.nucleo.app_nativo.inicio');
      const { message } = await resposta.json();
      if (!resposta.ok || !message) throw new Error();
      usar(JSON.stringify(message));
      // Sem os Termos por aceitar: guardados, cobririam o app sem sinal mesmo depois do aceite.
      await gravar('inicio', JSON.stringify({ ...message, termos: null }));
    };
    Promise.all([ler('inicio'), ler('papel')]).then(([guardado, papel]) => {
      mudarPapel(papel || undefined);
      if (guardado) usar(guardado);
      perguntar().catch(() => guardado ?? usar('{}'));
    });
  }, []);
  return inicio !== undefined;
}

/** Só na web (servidor.ts): aqui o 401 renova o token e, sem renovação, leva para Entrar. */
export const sessaoPerdida = (_resposta: Response) => false;
