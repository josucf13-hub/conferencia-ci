// Linha visual aprovada em 25/12/2026 (design/DESIGN.md e design/prototipos/marca.css do branch de marcas): paleta Mata,
// Bricolage Grotesque nos títulos e Atkinson Hyperlegible Next no resto. Toda tela lê cor, letra e medida daqui.
// Na web as cores são variáveis CSS, que trocam sozinhas entre dia e noite e entre Nota Fácil Caminhoneiro e Fechou Frete
// (`data-marca` no <html>). No celular, a cor é a do tema do aparelho ao abrir o app.
import { Appearance, Easing, Platform, StyleSheet } from 'react-native';

import { FRETE } from './identidade';

const dia = {
  fundo: '#F6F1E3', placa: '#FFFDF6', placa2: '#EAE5D5', tinta: '#0F2419', tinta2: '#44544B', linha: '#D9D3C0',
  controle: '#6F7F75', foco: '#0F2419', ok: '#00524B', sobreOk: '#FFFFFF', okFundo: '#D2EFEC', aviso: '#5E3500',
  avisoFundo: '#FCEBCB', erro: '#8F1D33', sobreErro: '#FFFFFF', erroFundo: '#FBE0E5', info: '#003A78', infoFundo: '#DCE8F8',
  marca: '#0B6B43', sobreMarca: '#FFFFFF', acao: '#0F2419', sobreAcao: '#FFFFFF', acaoForte: '#24402F', acaoFundo: '#DCEBDD',
  acento: '#F6F1E3', sobreAcento: '#0F2419', bordaPlaca: '#FFFDF6', bloco: '#FFFDF6', lado: '#EFE9D8', pe: '#E6DFCB', ladoAqui: '#FFFDF6',
};
type Cores = typeof dia;
const noite: Cores = {
  fundo: '#0D1A13', placa: '#15261D', placa2: '#20352A', tinta: '#EAF2EC', tinta2: '#A9BBB0', linha: '#2C4136',
  controle: '#6C8576', foco: '#EAF2EC', ok: '#C5E2BB', sobreOk: '#0D1A13', okFundo: '#27421F', aviso: '#FFEE9A',
  avisoFundo: '#3A3205', erro: '#FFB0C4', sobreErro: '#2A0A13', erroFundo: '#431320', info: '#B5DBFF', infoFundo: '#0A2640',
  marca: '#0B6B43', sobreMarca: '#FFFFFF', acao: '#F6F1E3', sobreAcao: '#0F2419', acaoForte: '#DDD5BD', acaoFundo: '#20352A',
  acento: '#F6F1E3', sobreAcento: '#0F2419', bordaPlaca: '#2C4136', bloco: '#15261D', lado: '#0A140F', pe: '#1A2E24', ladoAqui: '#20352A',
};
// A regra da troca: no Nota Fácil Caminhoneiro o cabeçalho é Tinta Mata e o botão é Verde Mata; no Fechou Frete, o contrário.
const emissorDia: Partial<Cores> = {
  marca: '#0F2419', acao: '#0B6B43', acaoForte: '#085233', acento: '#B4F0D2', sobreAcento: '#0F2419',
};
const emissorNoite: Partial<Cores> = {
  marca: '#1F4A38', acao: '#B4F0D2', sobreAcao: '#0D1A13', acaoForte: '#8FDDB6', acento: '#B4F0D2', sobreAcento: '#0D1A13',
};
// No computador a tela fica numa folha clara (casca.tsx, `data-folha`): o fundo é o da placa, e a placa vira bloco de tom.
const folhaDia: Partial<Cores> = { fundo: '#FFFDF6', bloco: '#F3EEDF', bordaPlaca: '#F3EEDF' };
const folhaNoite: Partial<Cores> = { fundo: '#15261D', bloco: '#1A2E24', bordaPlaca: '#1A2E24' };
/** Fundo do ícone do Nota Fácil Caminhoneiro. Só ícone e abertura, nunca texto. */
export const MENTA_VIVA = '#4CCB8F';

const web = Platform.OS === 'web';
const variavel = (nome: string) => `--${nome.replace(/[A-Z]/g, (l) => `-${l.toLowerCase()}`)}`;
const css = (cores: Partial<Cores>) => Object.entries(cores).map(([nome, valor]) => `${variavel(nome)}:${valor}`).join(';');

/** As cores da tela. Na web, `var(--...)`; no celular, o valor do tema do aparelho, na marca do app. */
export const cor: Cores = web
  ? (Object.fromEntries(Object.keys(dia).map((nome) => [nome, `var(${variavel(nome)})`])) as Cores)
  : Appearance.getColorScheme() === 'dark'
    ? { ...noite, ...(FRETE ? {} : emissorNoite) }
    : { ...dia, ...(FRETE ? {} : emissorDia) };
// shortcut: no celular a troca de dia para noite com o app aberto só vale ao abrir de novo, porque as folhas de estilo
// são feitas uma vez; trocar por estilos que leem o tema na hora se a troca ao vivo for pedida.

if (web && typeof document !== 'undefined' && !document.getElementById('tema')) {
  const noiteCss = `color-scheme:dark;${css(noite)}`;
  const nota = (escuro: boolean) => css(escuro ? emissorNoite : emissorDia);
  const folha = document.createElement('style');
  folha.id = 'tema';
  folha.textContent = [
    `:root{color-scheme:light;${css(dia)}}`,
    `:root[data-marca=emissor]{${nota(false)}}`,
    `@media (prefers-color-scheme:dark){:root:not([data-theme=light]){${noiteCss}}:root[data-marca=emissor]:not([data-theme=light]){${nota(true)}}}`,
    `:root[data-theme=dark]{${noiteCss}}:root[data-theme=dark][data-marca=emissor]{${nota(true)}}`,
    `[data-item]:not([aria-current]):hover{background:var(--pe)!important}`,
    `@media (pointer:coarse){[data-item]{min-height:48px!important}}`, // tablet deitado: o menu do lado com alvo de dedo
    `[data-linha]:hover{background:var(--bloco)}`,
    `[data-cartao]:hover{border-color:var(--controle)!important}`,
    `[data-cartao]:active{background:var(--placa2)!important}`,
    `[data-folha]{${css(folhaDia)}}`,
    `@media (prefers-color-scheme:dark){:root:not([data-theme=light]) [data-folha]{${css(folhaNoite)}}}`,
    `:root[data-theme=dark] [data-folha]{${css(folhaNoite)}}`,
    `body{background:var(--fundo);color:var(--tinta)}`,
    // Quem pede menos movimento vê o quadro final na hora.
    `@media (prefers-reduced-motion:reduce){*{animation-duration:1ms!important;animation-delay:0s!important;animation-iteration-count:1!important;transition-duration:1ms!important}}`,
    `:focus-visible{outline:3px solid var(--foco);outline-offset:3px}`,
    `[data-viva] :focus-visible{outline-color:var(--sobre-marca)}`, // sobre o verde, a cor de foco comum dá 2,5:1
  ].join('\n');
  document.head.appendChild(folha);
  document.documentElement.dataset.marca ??= 'emissor';
  const escolhido = localStorage.getItem('tema');
  if (escolhido) document.documentElement.dataset.theme = escolhido;
}

/** Troca entre dia e noite neste aparelho (só na web, onde as cores são variáveis). */
export function trocarTema() {
  const raiz = document.documentElement;
  const escuro = raiz.dataset.theme ? raiz.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme:dark)').matches;
  localStorage.setItem('tema', (raiz.dataset.theme = escuro ? 'light' : 'dark'));
}

// As letras vêm com o app (public/fontes, OFL 1.1). shortcut: no celular ainda é a letra do sistema; embutir as duas
// com o plugin do expo-font quando o Frete, que mexe nas dependências, estiver no main.
export const letra = {
  titulo: web ? '"Bricolage Grotesque", system-ui, sans-serif' : undefined,
  texto: web ? '"Atkinson Hyperlegible Next", system-ui, sans-serif' : undefined,
  pesoTitulo: '800' as const,
};

/** Placa 28, botão 22, campo 16; selo e chip, redondos. */
export const raio = { placa: 28, botao: 22, campo: 16, redondo: 999 };

/** Margem da tela 16 no celular e 32 no computador; 20 dentro da placa e entre placas (24 no computador). */
export const espaco = { tela: 16, telaLarga: 32, placa: 20, vao: 20, vaoLargo: 24, largura: 960 };

/** Alvo de toque: 48 no mínimo, 56 no botão e 76 na ação de estrada. */
export const alvo = { minimo: 48, botao: 56, estrada: 76 };

const soNaWeb = (estilo: object): object => (web ? estilo : {});
/** Movimento só de transform e opacity, em CSS: não para quando o app está ocupado. No aplicativo nativo, nada muda. */
export const move = {
  aperto: soNaWeb({ transitionProperty: 'transform', transitionDuration: '140ms', transitionTimingFunction: 'cubic-bezier(.16,1,.3,1)' }),
  chega: soNaWeb({
    animationKeyframes: { '0%': { opacity: 0, transform: 'translateY(8px)' }, '100%': { opacity: 1, transform: 'translateY(0px)' } },
    animationDuration: '200ms', animationTimingFunction: 'cubic-bezier(.16,1,.3,1)', animationFillMode: 'backwards',
  }),
};
/** As animações prontas para `style`: os quadros só valem dentro do StyleSheet.create. */
export const anima = StyleSheet.create({
  chega: move.chega,
  /** O conteúdo que toma o lugar dos blocos de carregando.tsx: só opacidade, para nada andar. */
  surge: soNaWeb({
    animationKeyframes: { '0%': { opacity: 0.5 }, '100%': { opacity: 1 } },
    animationDuration: '180ms', animationTimingFunction: 'ease-out', animationFillMode: 'backwards',
  }),
  /** O carimbo que bate no papel quando a Nota é autorizada, e o símbolo no primeiro acesso. */
  carimbo: soNaWeb({
    animationKeyframes: {
      '0%': { opacity: 0, transform: 'scale(1.9) rotate(-16deg)' },
      '55%': { opacity: 1, transform: 'scale(.92) rotate(2deg)' },
      '100%': { opacity: 1, transform: 'scale(1) rotate(0deg)' },
    },
    animationDuration: '420ms', animationTimingFunction: 'cubic-bezier(.3,0,.2,1)', animationFillMode: 'backwards',
  }),
  /** O papel que está indo para a SEFAZ. */
  viaja: soNaWeb({
    animationKeyframes: { '0%': { transform: 'translateY(0px) rotate(0deg)' }, '100%': { transform: 'translateY(-7px) rotate(-1.2deg)' } },
    animationDuration: '900ms', animationTimingFunction: 'cubic-bezier(.45,0,.55,1)', animationIterationCount: 'infinite', animationDirection: 'alternate',
  }),
  /** A luz que passa pelo papel enquanto o app lê ou envia. Parada, fica fora dele. */
  luz: soNaWeb({
    transform: 'translateY(-100%)',
    animationKeyframes: { '0%': { transform: 'translateY(-100%)' }, '100%': { transform: 'translateY(100%)' } },
    animationDuration: '2200ms', animationTimingFunction: 'cubic-bezier(.45,0,.55,1)', animationIterationCount: 'infinite',
    backgroundImage: 'linear-gradient(to bottom, rgba(79,208,140,0) 45%, rgba(79,208,140,.42) 99%, #4FD08C 99%)',
  }),
});
/** Um atrás do outro, na ordem em que se lê. */
export const atraso = (ms: number) => soNaWeb({ animationDelay: `${ms}ms` });
/** De 140 a 300 ms, só quando algo chegou, gravou ou mudou. */
export const movimento = { curto: 140, longo: 300, saida: Easing.bezier(0.16, 1, 0.3, 1) };

/** Tamanhos de letra: texto 18, rótulo 14, título 1,2 rem, título da tela 1,8 a 2,5 rem, valor 2,4 a 3,2 rem. */
export const tamanho = { texto: 18, apoio: 16, rotulo: 14, titulo: 20, tituloTela: 30, valor: 40 };
