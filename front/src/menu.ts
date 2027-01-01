// O menu do computador (design/DESIGN.md, "Painel do computador"): uma lista por perfil. O Fechou Frete tem as listas
// dele e só acrescenta aqui os perfis dele; a casca (casca.tsx) desenha qualquer uma.
import type { NomeIcone } from './icones';
import type { Falta } from './para-emitir';

/** O que a casca sabe sobre quem está usando, para marcar os itens e mostrar só os que servem a essa pessoa. */
export type Marcas = { rascunhos: number; gestor?: boolean; frota?: boolean; cnta?: boolean; viagens?: boolean; falta: Falta[] };
export type ItemDoMenu = {
  href: string;
  nome: string;
  icone: NomeIcone;
  /** Outras telas em que este item é o atual. */
  tambem?: string[];
  marca?: (m: Marcas) => number | 'Falta' | undefined;
  /** Sem ele, o item aparece sempre. */
  quando?: (m: Marcas) => boolean;
};
export type MenuDoLado = { acoes: ItemDoMenu[]; grupos: { titulo?: string; itens: ItemDoMenu[] }[] };

const falta = (qual: Falta) => (m: Marcas) => (m.falta.includes(qual) ? ('Falta' as const) : undefined);
const acao: ItemDoMenu = { href: '/nota', nome: 'Criar nota', icone: 'plus' };
const notas: ItemDoMenu[] = [
  { href: '/inicio', nome: 'Início', icone: 'house' },
  { href: '/notas', nome: 'Notas', icone: 'files', tambem: ['/nota', '/preparada'] },
  { href: '/notas?situacao=rascunhos', nome: 'Rascunhos', icone: 'file-pen', marca: (m) => m.rascunhos || undefined },
];
const viagens: ItemDoMenu = { href: '/inicio', nome: 'Suas viagens', icone: 'truck', tambem: ['/viagens', '/viagem'] };
// O caminhoneiro que também dirige pela frota de uma Empresa, com a mesma conta.
const pelaFrota: ItemDoMenu = { ...viagens, href: '/viagens', nome: 'Viagens pela frota', quando: (m) => Boolean(m.viagens) };
const plano: ItemDoMenu = { href: '/plano', nome: 'Plano', icone: 'receipt' };
const ajuda: ItemDoMenu = { href: '/chamados', nome: 'Ajuda', icone: 'circle-help' };

const doCaminhao: ItemDoMenu[] = [
  { href: '/documentos?ver=caminhao', nome: 'Caminhão', icone: 'truck', marca: falta('caminhao') },
  { href: '/documentos?ver=rntrc', nome: 'RNTRC', icone: 'id-card', marca: falta('rntrc') },
  { href: '/documentos?ver=seguro', nome: 'Seguro da carga', icone: 'shield-check' },
  { href: '/documentos?ver=aparelho', nome: 'Aparelho que emite', icone: 'smartphone' },
];

// As telas de Empresa (app/empresa.tsx), uma a uma. No celular, quem faz esse papel é o índice dela.
const daEmpresa: ItemDoMenu[] = (
  [
    { href: '/empresa?ver=motoristas', nome: 'Motoristas', icone: 'id-card' },
    { href: '/empresa?ver=caminhoes', nome: 'Caminhões', icone: 'truck', marca: falta('caminhao') },
    { href: '/empresa?ver=equipe', nome: 'Equipe', icone: 'users' },
    { href: '/empresa?ver=aparelhos', nome: 'Aparelhos', icone: 'smartphone' },
    { href: '/empresa?ver=certificado', nome: 'Certificado', icone: 'key-round', marca: falta('certificado') },
    { href: '/empresa?ver=dados', nome: 'Dados da Empresa', icone: 'building-2', marca: (m) => falta('emitente')(m) ?? falta('rntrc')(m) },
    { href: '/empresa?ver=estado', nome: 'Liberação no estado', icone: 'map-pin', marca: falta('estado') },
  ] satisfies ItemDoMenu[]
).map((i) => ({ ...i, quando: (m: Marcas) => Boolean(m.gestor) }));

const comCnta = (m: Marcas) => m.cnta !== false;

export type Perfil = 'cnpj' | 'cpf' | 'empresa' | 'motorista';
// Até o servidor dizer quem entrou, só o que serve a todos.
export const DE_TODOS: MenuDoLado = { acoes: [], grupos: [{ itens: notas }, { titulo: 'Conta', itens: [ajuda] }] };

export const MENU: Record<Perfil, MenuDoLado> = {
  cnpj: {
    acoes: [acao],
    grupos: [
      { itens: [...notas, pelaFrota] },
      {
        titulo: 'Para emitir',
        itens: [
          { href: '/documentos?ver=certificado', nome: 'Certificado', icone: 'key-round', marca: falta('certificado') },
          { href: '/documentos?ver=estado', nome: 'Liberação no estado', icone: 'map-pin', marca: falta('estado') },
          ...doCaminhao,
        ],
      },
      { titulo: 'Conta', itens: [plano, ajuda] },
    ],
  },
  // O autônomo não tem certificado, liberação no estado nem plano. Com a CNTA fechada, ele monta a Nota aqui e emite na
  // Nota Fiscal Fácil: sem vínculo nem aparelho que emite.
  cpf: {
    acoes: [acao],
    grupos: [
      { itens: [...notas, pelaFrota] },
      { titulo: 'Para emitir', itens: [
        { href: '/documentos', nome: 'Vínculo com a CNTA', icone: 'key-round', marca: falta('vinculo'), quando: comCnta },
        { href: '/documentos', nome: 'Só com CPF', icone: 'id-card', quando: (m) => !comCnta(m) },
        ...doCaminhao.map((i) => (i.nome === 'Aparelho que emite' ? { ...i, quando: comCnta } : i)),
      ] },
      { titulo: 'Conta', itens: [ajuda] },
    ],
  },
  // Sem caminhão próprio, a Empresa prepara a Nota para o TAC emitir. Equipe, certificado e plano são só do Gestor.
  empresa: {
    acoes: [
      { ...acao, quando: (m) => Boolean(m.frota) },
      { href: '/nota?preparar=1', nome: 'Preparar Nota', icone: 'plus', quando: (m) => !m.frota },
    ],
    grupos: [
      { itens: [...notas, { href: '/preparadas', nome: 'Notas preparadas', icone: 'send' }, { ...viagens, href: '/viagens', quando: (m) => Boolean(m.viagens) }] },
      { titulo: 'Empresa', itens: daEmpresa },
      { titulo: 'Conta', itens: [
        { ...plano, quando: (m) => Boolean(m.gestor) },
        ajuda,
      ] },
    ],
  },
  // Quem só dirige pela frota de uma Empresa: o Início dele são as viagens.
  motorista: { acoes: [], grupos: [{ itens: [viagens] }, { titulo: 'Conta', itens: [ajuda] }] },
};

/** O menu só com o que serve a quem entrou. */
export function menuDe(perfil: Perfil | undefined, m: Marcas): MenuDoLado {
  const serve = (i: ItemDoMenu) => !i.quando || i.quando(m);
  const { acoes, grupos } = perfil ? MENU[perfil] : DE_TODOS;
  return { acoes: acoes.filter(serve), grupos: grupos.map((g) => ({ ...g, itens: g.itens.filter(serve) })).filter((g) => g.itens.length) };
}

/** O item do menu em que a pessoa está: o endereço igual ganha; depois, a tela sem os parâmetros. */
export function itemAtual(menu: MenuDoLado, caminho: string, ver?: string) {
  const itens = menu.grupos.flatMap((g) => g.itens);
  return itens.find((i) => i.href === (ver ? `${caminho}?${ver}` : caminho)) ?? itens.find((i) => i.href === caminho || i.tambem?.includes(caminho));
}
