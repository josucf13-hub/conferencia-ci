// O que as telas da Empresa dividem: os dados do servidor, o recado que passa de uma tela para a outra e a lista com ficha.
// As telas são a mesma rota: /empresa é o índice, ?ver= abre uma parte e &qual= a ficha de alguém ("novo" é adicionar).
import { router, useFocusEffect, useNavigation, type Href } from 'expo-router';
import { useCallback, useState, useSyncExternalStore, type ReactNode } from 'react';
import { type ViewStyle, View } from 'react-native';

import { chamar } from '../api';
import { chaveDe } from '../cidade';
import { Campo } from '../componentes';
import type { Convite } from '../convites';
import { porque } from '../mensagem';
import { cadastroMudou } from '../para-emitir';
import { Aviso, BotaoLink, Coluna, Duas, LinhaLink, Lista, Placa, Tela, Texto, Titulo, useLargo, Voltar } from '../pecas';
import { useVez } from '../sinal';

export const API = 'rota.nucleo.empresa.';
export type Linha = Record<string, string | number | null> & { name: string };
export type Minha = {
  empresa: null | Linha;
  aviso_rntrc?: string | null;
  eu?: { membro: string; papel: string; pode_emitir: number; dirige?: boolean };
  veiculos?: Linha[];
  motoristas?: Linha[];
  equipe?: Linha[];
  aparelhos?: Linha[];
  certificado_validade?: string | null;
  convites: Convite[];
  produtor_rural?: boolean; // a chave do Desk (#123)
  aviso?: string | null;
};
/** `em`: a tela que mostra. `novo`: quem acabou de entrar na lista, que aparece primeiro. */
type Recado = { em: string; texto: string; tom?: 'ok' | 'aviso'; novo?: string };

// Cada tela aberta fica por baixo da seguinte: o que uma salva, a outra mostra sem esperar. Ao sair da Empresa, esquece.
let guardado: { minha?: Minha; recado?: Recado } = {};
const ouvintes = new Set<() => void>();
const guardar = (novo: typeof guardado) => {
  guardado = { ...guardado, ...novo };
  ouvintes.forEach((ouvinte) => ouvinte());
};
const ouvir = (ouvinte: () => void) => {
  ouvintes.add(ouvinte);
  return () => {
    ouvintes.delete(ouvinte);
    if (!ouvintes.size) guardado = {};
  };
};
const ler = () => guardado;
const useGuardado = () => useSyncExternalStore(ouvir, ler, ler);

export function useMinha() {
  const { minha } = useGuardado();
  const [erro, setErro] = useState('');
  const vez = useVez();
  useFocusEffect(
    useCallback(() => {
      chamar(`${API}minha`).then((m: Minha) => (setErro(''), guardar({ minha: m })), (e) => setErro(porque(e)));
    }, [vez]),
  );
  return { minha, erro };
}

/** Faz, relê a Empresa e deixa o recado na tela `em`. Devolve se deu certo; a recusa fica em `erro`, para a tela pôr no lugar. */
export function useAgir(em: string) {
  const [erro, setErro] = useState('');
  const [agindo, setAgindo] = useState(false);
  async function agir(acao: () => Promise<unknown>, texto = '', depois: { em?: string; novo?: (m: Minha) => string | undefined } = {}) {
    setErro('');
    setAgindo(true);
    guardar({ recado: undefined });
    try {
      const ressalva = await acao(); // a ação que só deu certo em parte devolve { aviso }
      const minha: Minha = await chamar(`${API}minha`);
      const aviso = (ressalva as { aviso?: string } | undefined)?.aviso;
      guardar({ minha, recado: texto ? { em: depois.em ?? em, texto: aviso ?? texto, tom: aviso ? 'aviso' : 'ok', novo: depois.novo?.(minha) } : undefined });
      cadastroMudou();
      return true;
    } catch (e) {
      setErro(porque(e));
      return false;
    } finally {
      setAgindo(false);
    }
  }
  return { agir, erro, agindo };
}

export function Recados({ em }: { em: string }) {
  const { recado } = useGuardado();
  useFocusEffect(useCallback(() => () => void (guardado.recado?.em === em && guardar({ recado: undefined })), [em]));
  return recado?.em === em ? <Aviso tom={recado.tom} texto={recado.texto} /> : null;
}

/** Em qual campo a recusa do servidor se mostra; sem nenhum, ela fica junto do botão. */
export const campoDoErro = <C extends string>(erro: string, campos: Record<C, RegExp>) => (Object.keys(campos) as C[]).find((c) => erro && campos[c].test(erro));

export const para = (ver: string, qual?: string): Href => ({ pathname: '/empresa', params: qual ? { ver, qual } : { ver } });

/** O que o Gestor ainda precisa fazer para a primeira Nota sair, na ordem: dados, caminhão e motorista. */
export function proximoPasso(minha?: Minha): { ver: string; href: Href; texto: string } | undefined {
  const e = minha?.empresa;
  if (!e || minha.eu?.papel !== 'Gestor') return undefined;
  const passo = (ver: string, texto: string, qual?: string) => ({ ver, href: para(ver, qual), texto });
  if (!['regime', 'inscricao_estadual', 'logradouro', 'rntrc'].every((c) => e[c]) || !(e.pix || e.banco)) return passo('dados', 'Conferir os dados da Empresa');
  if (!minha.veiculos?.some((v) => v.tipo === 'Tração')) return passo('caminhoes', 'Cadastrar o caminhão', 'novo');
  return minha.motoristas?.length ? undefined : passo('motoristas', 'Cadastrar quem dirige');
}

/** Salvou uma parte: leva à próxima que falta, ou à primeira Nota. Só logo depois de salvar. */
export function Seguir({ em }: { em: string }) {
  const { minha, recado } = useGuardado();
  const passo = proximoPasso(minha);
  if (recado?.em !== em || passo?.ver === em) return null;
  return <BotaoLink icone={passo ? 'chevron-right' : 'plus'} href={passo?.href ?? '/nota'} texto={passo?.texto ?? 'Criar nota'} />;
}

/** Volta à tela de onde a pessoa veio, com o que ela já tem; quem entrou direto na ficha vai para a lista. */
export function useVoltar() {
  const navegacao = useNavigation();
  return (ver?: string) => {
    if (!navegacao.isFocused()) return; // já foi para outra tela enquanto salvava
    const estado = navegacao.getState();
    const antes = estado?.routes[estado.index - 1];
    const { ver: parte, qual } = (antes?.params ?? {}) as { ver?: string; qual?: string };
    if (antes?.name === 'empresa' && parte === ver && !qual) router.back();
    else router.navigate(ver ? para(ver) : '/empresa');
  };
}

/** Uma parte da Empresa, com Voltar para o índice. */
export function Parte({ titulo, children }: { titulo: string; children: ReactNode }) {
  const voltar = useVoltar();
  return (
    <Tela estreita>
      <Voltar href="/empresa" texto="Empresa" acao={() => voltar()} />
      <Titulo>{titulo}</Titulo>
      {children}
    </Tela>
  );
}

/** O começo de uma ficha: no celular o nome é o título da tela; no computador, o da placa ao lado da lista. */
export function Ficha({ titulo, children }: { titulo: string; children: ReactNode }) {
  const largo = useLargo();
  return (
    <>
      {largo ? null : <Titulo>{titulo}</Titulo>}
      <Placa titulo={largo ? titulo : undefined}>{children}</Placa>
    </>
  );
}

export type Item = { id: string; titulo: string; sub?: string; selo?: ReactNode; procura?: string; ficha: ReactNode };
export const MUITOS = 8; // a partir daqui, a lista ganha o campo de procurar

/** Pelo nome, sem acento nem maiúscula, ou por 3 números seguidos do que está em `procura`. */
export function achaNaBusca(busca: string, titulo: string, procura = '') {
  const numeros = busca.replace(/\D/g, '');
  return chaveDe(`${titulo} ${procura}`).includes(chaveDe(busca)) || (numeros.length > 2 && procura.includes(numeros));
}

export function ListaComFicha(props: { ver: string; qual?: string; titulo: string; ajuda: string; vazio: string; procurar: string; itens: Item[]; antes?: ReactNode; adicionar?: { texto: string; tela: ReactNode } }) {
  const { ver, qual, titulo, itens, adicionar } = props;
  const largo = useLargo();
  const voltar = useVoltar();
  const { recado } = useGuardado();
  const [busca, setBusca] = useState('');
  const novo = recado?.em === ver ? recado.novo : undefined;
  const aberta = qual === 'novo' ? adicionar?.tela : itens.find((i) => i.id === qual)?.ficha;

  if (aberta && !largo)
    return (
      <Tela estreita>
        <Voltar href={para(ver)} texto={titulo} acao={() => voltar(ver)} />
        {aberta}
      </Tela>
    );

  const serve = (i: Item) => i.id === novo || achaNaBusca(busca, i.titulo, i.procura);
  const achados = itens.filter(serve).sort((a, b) => Number(b.id === novo) - Number(a.id === novo));
  const lista = (
    <>
      <Recados em={ver} />
      <Seguir em={ver} />
      {props.antes}
      {adicionar ? <BotaoLink icone="plus" texto={adicionar.texto} href={para(ver, 'novo')} push={!largo} /> : null}
      <Placa>
        {itens.length >= MUITOS ? <Campo rotulo={props.procurar} valor={busca} mudar={setBusca} autoCorrect={false} /> : null}
        {achados.length ? (
          <Lista>
            {achados.map((i) => (
              <LinhaLink key={i.id} titulo={i.titulo} sub={i.sub} selo={i.selo} href={para(ver, i.id)} push={!largo} atual={largo && i.id === qual} />
            ))}
          </Lista>
        ) : (
          <Texto>{itens.length ? 'Ninguém na lista com isso. Confira o que você digitou.' : props.vazio}</Texto>
        )}
      </Placa>
    </>
  );
  return (
    <Tela estreita={!largo}>
      <Voltar href="/empresa" texto="Empresa" acao={() => voltar()} />
      <Titulo>{titulo}</Titulo>
      {largo ? (
        <Duas>
          <Coluna estreita>{lista}</Coluna>
          <Coluna alta>
            {/* Presa no alto: com a lista comprida, a ficha de quem está embaixo abre à vista. A ficha comprida rola sozinha. */}
            <View style={{ position: 'sticky', top: 24, gap: 24, maxHeight: 'calc(100vh - 72px)', overflowY: 'auto' } as unknown as ViewStyle}>{aberta ?? (itens.length ? <Placa><Texto>{props.ajuda}</Texto></Placa> : null)}</View>
          </Coluna>
        </Duas>
      ) : (
        lista
      )}
    </Tela>
  );
}
