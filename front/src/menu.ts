// O menu do computador (design/DESIGN.md, "Painel do computador"): uma lista por perfil. O Fechou Frete tem as listas
// dele e só acrescenta aqui os perfis dele; a casca (casca.tsx) desenha qualquer uma.
import type { NomeIcone } from './icones';
import type { Falta } from './para-emitir';

/** O que a casca sabe sobre quem está usando, para marcar os itens e mostrar só os que servem a essa pessoa. */
export type Marcas = { rascunhos: number; gestor?: boolean; frota?: boolean; atribui?: boolean; cnta?: boolean; frete?: boolean; produtor?: boolean; viagens?: boolean; falta: Falta[] };
export type ItemDoMenu = {
  href: string;
  nome: string;
  icone: NomeIcone;
  /** Outras telas em que este item é o atual. */
  tambem?: string[];
  /** Começa uma coisa nova: nunca é o item atual. */
  comeca?: boolean;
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

// O Frete, com "Frete ligado" no Desk (#92): as mesmas telas de /frete, por perfil, sem as que a pessoa abre por dentro de outra.
const comFrete = (m: Marcas) => Boolean(m.frete);
const doGestor = (m: Marcas) => comFrete(m) && Boolean(m.gestor);
const abrir: ItemDoMenu = { href: '/frete', nome: 'Abrir o Frete', icone: 'truck', tambem: ['/frete/motorista', '/frete/entrega', '/frete/localizacao'], quando: comFrete };
// Quem dirige cada Viagem (#112): a Transportadora com frota e o Caminhoneiro com mais de um caminhão.
const doAtribuir = (m: Marcas) => comFrete(m) && Boolean(m.atribui);
const atribuir: ItemDoMenu = { href: '/frete/atribuir', nome: 'Atribuir Frete', icone: 'users', tambem: ['/frete/motoristas'], quando: doAtribuir };
const entidade: ItemDoMenu = { href: '/entidade', nome: 'Administro uma Entidade', icone: 'user', quando: comFrete };
const mural: ItemDoMenu = { href: '/frete/mural', nome: 'Mural de Cargas', icone: 'search', quando: comFrete };
const fretes: ItemDoMenu[] = [
  { href: '/frete/fretes', nome: 'Meus Fretes', icone: 'files', quando: comFrete },
  { href: '/frete/contratos', nome: 'Contratos por período', icone: 'calendar', quando: comFrete },
  { href: '/frete/pagamentos', nome: 'Pagamentos', icone: 'banknote', quando: comFrete },
];
const reputacao: ItemDoMenu = { href: '/frete/reputacao', nome: 'Reputação', icone: 'flag', quando: comFrete };
const avisos: ItemDoMenu = { href: '/frete/avisos', nome: 'Avisos', icone: 'bell', quando: comFrete };
const minhaViagem: ItemDoMenu = { href: '/frete/viagem', nome: 'Minha Viagem', icone: 'route', quando: comFrete };
const doCaminhoneiro = { titulo: 'Frete', itens: [
  abrir,
  mural,
  minhaViagem,
  atribuir,
  ...fretes,
  { href: '/frete/resumo', nome: 'Resumo do mês', icone: 'receipt' as const, quando: comFrete },
  reputacao,
  avisos,
  entidade,
] };
const freteDaEmpresa = { titulo: 'Frete', itens: [
  abrir,
  { href: '/frete/publicar', nome: 'Publicar uma Carga', icone: 'plus' as const, quando: comFrete },
  { href: '/frete/minhas', nome: 'Minhas Cargas', icone: 'package' as const, quando: comFrete },
  mural,
  atribuir,
  ...fretes,
  { ...reputacao, quando: doGestor }, // pela Empresa, quem avalia e contesta é o Gestor (#120)
  { href: '/frete/patrocinio', nome: 'Patrocínio do plano', icone: 'users' as const, quando: (m: Marcas) => doGestor(m) && !m.produtor },
  avisos,
  entidade,
] };
// Quem só dirige não contrata: o convite, a Viagem e os avisos dele.
const freteDeQuemDirige = { titulo: 'Frete', itens: [abrir, minhaViagem, avisos] };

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
      doCaminhoneiro,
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
      doCaminhoneiro,
      { titulo: 'Conta', itens: [ajuda] },
    ],
  },
  // Sem caminhão próprio, a Empresa prepara a Nota para o TAC emitir. Equipe, certificado e plano são só do Gestor.
  // Com o Frete ligado, o botão principal da Transportadora é Atribuir Frete (#127), e Criar nota desce para a lista.
  empresa: {
    acoes: [
      atribuir,
      { ...acao, quando: (m) => Boolean(m.frota) && !doAtribuir(m) },
      { href: '/nota?preparar=1', nome: 'Preparar Nota', icone: 'plus', quando: (m) => !m.frota },
    ],
    grupos: [
      { itens: [...notas, { ...acao, comeca: true, quando: doAtribuir }, { href: '/preparadas', nome: 'Notas preparadas', icone: 'send' }, { ...viagens, href: '/viagens', quando: (m) => Boolean(m.viagens) }] },
      freteDaEmpresa,
      { titulo: 'Empresa', itens: daEmpresa },
      { titulo: 'Conta', itens: [
        { ...plano, quando: (m) => Boolean(m.gestor) },
        ajuda,
      ] },
    ],
  },
  // Quem só dirige pela frota de uma Empresa: o Início dele são as viagens.
  motorista: { acoes: [], grupos: [{ itens: [viagens] }, freteDeQuemDirige, { titulo: 'Conta', itens: [ajuda] }] },
};

/** O menu só com o que serve a quem entrou. */
export function menuDe(perfil: Perfil | undefined, m: Marcas): MenuDoLado {
  const serve = (i: ItemDoMenu) => !i.quando || i.quando(m);
  const { acoes, grupos } = perfil ? MENU[perfil] : DE_TODOS;
  return { acoes: acoes.filter(serve), grupos: grupos.map((g) => ({ ...g, itens: g.itens.filter(serve) })).filter((g) => g.itens.length) };
}

/** O item do menu em que a pessoa está: o endereço igual ganha; depois, a tela sem os parâmetros. */
export function itemAtual(menu: MenuDoLado, caminho: string, ver?: string) {
  const itens = menu.grupos.flatMap((g) => g.itens).filter((i) => !i.comeca);
  return itens.find((i) => i.href === (ver ? `${caminho}?${ver}` : caminho)) ?? itens.find((i) => i.href === caminho || i.tambem?.includes(caminho));
}
