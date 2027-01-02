import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, OssoLinhas, OssoPlaca } from '../../carregando';
import { Botao, Escolha, useAcao } from '../../componentes';
import { FECHADO, quando } from '../../frete';
import { Icone } from '../../icone';
import { ligada, ligar, TEM } from '../../notificacao';
import { Aviso, botoes, Coluna, daEscolha, Duas, e, Lista, Marcar, Placa, Recolhido, Tela, Texto, Titulo, Vazio } from '../../pecas';
import { useNaVolta } from '../../reler';
import { cor } from '../../tema';

type UmAviso = { name: string; assunto: string; texto: string; quando: string; lido: boolean };
type Pagina = { avisos: UmAviso[]; tem_mais: boolean; nao_lidos: number };
type Lidos = Pick<Pagina, 'avisos' | 'tem_mais'>;
type Preferencias = { tipos: { tipo: string; rotulo: string; fixo: boolean; canais: string[] }[]; whatsapp: boolean };
const CANAIS = { app: 'Nesta tela', celular: 'Notificação no celular', email: 'E-mail' };
const WHATSAPP = { whatsapp: 'WhatsApp' };

const fora = (lista: UmAviso[], de: UmAviso[]) => lista.filter((a) => !de.some((x) => x.name === a.name));
/** A primeira página de agora por cima do que está aberto: o que a pessoa está lendo como novo não muda de lugar, e as páginas antigas continuam. */
function emendar(antes: Lidos | undefined, p: Pagina): Lidos {
  if (!antes) return p;
  const novos = new Set(antes.avisos.filter((a) => !a.lido).map((a) => a.name));
  const agora = p.avisos.map((a) => ({ ...a, lido: a.lido && !novos.has(a.name) }));
  const antigos = fora(antes.avisos, p.avisos);
  return antigos.length < antes.avisos.length ? { avisos: [...agora, ...antigos], tem_mais: antigos.length ? antes.tem_mais : p.tem_mais } : { avisos: agora, tem_mais: p.tem_mais };
}

/** Central de avisos (#121, #127): os por ler primeiro, os lidos depois e, recolhido, por onde a pessoa recebe cada tipo. */
export default function Avisos() {
  const [pagina, setPagina] = useState<Lidos>();
  const [escolhas, setEscolhas] = useState<Preferencias>();
  const [noCelular, setNoCelular] = useState<boolean>();
  const { erro, ocupado, agir, calado } = useAcao();
  const vez = useRef(0); // a leitura que ficou para trás não passa por cima da nova
  const avisos = pagina?.avisos;

  const ler = useCallback(async () => {
    const esta = ++vez.current;
    const p: Pagina = await chamar('rota.nucleo.avisos.meus?inicio=0');
    if (esta !== vez.current) return;
    setPagina((antes) => emendar(antes, p));
    if (p.nao_lidos && p.avisos[0]) await chamar('rota.nucleo.avisos.lidos', { ate: p.avisos[0].quando });
    const canais: Preferencias = await chamar('rota.nucleo.avisos.preferencias');
    if (esta === vez.current) setEscolhas(canais);
    setNoCelular(await ligada());
  }, []);
  const maisAntigos = () => agir(async () => {
    const p: Pagina = await chamar(`rota.nucleo.avisos.meus?inicio=${avisos!.length}`);
    // Um aviso que chega no meio empurra a lista: o que já está na tela não entra de novo.
    setPagina((antes) => ({ tem_mais: p.tem_mais, avisos: [...antes!.avisos, ...fora(p.avisos, antes!.avisos)] }));
  });
  useEffect(() => void agir(ler), [agir, ler]);
  useNaVolta(() => calado(ler));
  useFocusEffect(useCallback(() => () => setPagina((p) => p && { ...p, avisos: p.avisos.map((a) => ({ ...a, lido: true })) }), [])); // saiu da tela: na volta, estes já são lidos

  if (erro === FECHADO) return <Tela><Titulo>Avisos</Titulo><Aviso texto={erro} /></Tela>;
  const porLer = avisos?.filter((a) => !a.lido) ?? [];
  const lidos = avisos?.filter((a) => a.lido) ?? [];
  const lista = (quais: UmAviso[]) => <Lista>{quais.map((a) => <Um key={a.name} a={a} />)}</Lista>;
  return (
    <Tela>
      <Titulo>Avisos</Titulo>
      <Aviso texto={erro} />
      {!avisos && !erro && <Carregando oque="Buscando os seus avisos"><OssoPlaca><OssoLinhas n={4} /></OssoPlaca></Carregando>}
      {!!erro && (!avisos || !escolhas) && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={() => agir(ler)} />}
      {!!avisos && (
        <Duas>
          <Coluna>
            {!avisos.length && <Vazio titulo="Nenhum aviso ainda." texto="Quando algo mudar na sua Viagem, na Nota ou no pagamento, aparece aqui." />}
            {!!porLer.length && <Placa titulo={`Por ler (${porLer.length})`}>{lista(porLer)}</Placa>}
            {!!lidos.length && <Placa titulo="Já lidos">{lista(lidos)}</Placa>}
            {pagina!.tem_mais && <Botao e={botoes} secundario texto="Ver mais antigos" ocupado={ocupado} acao={maisAntigos} />}
            <Texto apoio>Os avisos ficam aqui por 90 dias.</Texto>
          </Coluna>
          <Coluna estreita>
            {TEM && noCelular === false && <NesteCelular ligou={() => setNoCelular(true)} />}
            {!!escolhas && <PorOnde escolhas={escolhas} mudou={(p) => { vez.current++; setEscolhas(p); }} />}
          </Coluna>
        </Duas>
      )}
    </Tela>
  );
}

const Um = ({ a }: { a: UmAviso }) => (
  <View style={e.situacao}>
    <Icone nome={a.lido ? 'check' : 'bell'} tamanho={24} cor={a.lido ? cor.tinta2 : cor.acao} />
    <View style={[e.encolhe, { gap: 4 }]}>
      <Text style={a.lido ? e.texto : e.forte}>{a.lido ? a.assunto : `Novo: ${a.assunto}`}</Text>
      <Texto apoio>{a.texto.replace(/R\$ /g, 'R$\u00a0')}</Texto>{/* o texto vem pronto do servidor: o valor não quebra de linha */}
      <Texto apoio>{quando(a.quando)}</Texto>
    </View>
  </View>
);

function NesteCelular({ ligou }: { ligou: () => void }) {
  const { erro, ocupado, agir } = useAcao();
  return (
    <Placa titulo="Neste celular">
      <Texto>Com a notificação ligada, o aviso aparece mesmo com o app fechado. Quem entrega é o Google, no Android, ou a Apple, no iPhone. Eles recebem o título e um texto sem os seus dados: o aviso inteiro fica aqui no app.</Texto>
      <Aviso texto={erro} />
      <Botao e={botoes} icone="bell" texto="Ligar a notificação" ocupado={ocupado} acao={() => agir(() => ligar().then(ligou))} />
    </Placa>
  );
}

/** Por onde sai cada tipo. O WhatsApp só aparece para quem o aceitou no cadastro. */
function PorOnde({ escolhas, mudou }: { escolhas: Preferencias; mudou: (p: Preferencias) => void }) {
  const [tipo, setTipo] = useState('');
  const { erro, agir, ocupado } = useAcao();
  const escolhido = escolhas.tipos.find((t) => t.tipo === tipo);
  const mudar = (canal: string, ligado: boolean) => {
    if (!ocupado) agir(async () => mudou(await chamar('rota.nucleo.avisos.escolher', { tipo, canal, ligado })));
  };
  return (
    <Placa>
      <Recolhido titulo="Por onde você recebe" nivel={2}>
        <Escolha e={daEscolha} rotulo="Escolha um tipo de aviso" opcoes={Object.fromEntries(escolhas.tipos.map((t) => [t.tipo, t.rotulo]))} valor={tipo} mudar={setTipo} />
        {!!escolhido && (
          <View role="group" aria-label={`${escolhido.rotulo}: receber por`}>
            <Text style={e.forte}>{`${escolhido.rotulo}: receber por`}</Text>
            {escolhido.fixo && <Texto apoio>Este aviso é importante e não se desliga: chega nesta tela, no celular e por e-mail.</Texto>}
            {Object.entries({ ...(!escolhido.fixo && CANAIS), ...(escolhas.whatsapp && WHATSAPP) }).map(([canal, nome]) => (
              <Marcar key={canal} texto={nome} marcado={escolhido.canais.includes(canal)} mudar={(ligado) => mudar(canal, ligado)} />
            ))}
          </View>
        )}
        <Aviso texto={erro} />
      </Recolhido>
    </Placa>
  );
}
