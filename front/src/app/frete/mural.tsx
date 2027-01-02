import { Link } from 'expo-router';
import { useCallback, useRef, useState, type ComponentRef } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, OssoLinhas } from '../../carregando';
import { Botao, Campo, Escolha } from '../../componentes';
import { dinheiro } from '../../dinheiro';
import { doAnuncio, FECHADO, quando, TIPOS_DE_CARGA, toneladas, type Carga } from '../../frete';
import { Aviso, botoes, Chamada, daEscolha, e, Lista, Placa, Selo, Tela, Texto, useLargo, Valor, Vazio } from '../../pecas';
import { useAoVoltar } from '../../reler';
import { alvo } from '../../tema';
import { porque } from '../../mensagem';

const TODOS = { '': 'Todos os tipos', ...Object.fromEntries(TIPOS_DE_CARGA.map((t) => [t, t])) };
const NENHUM = { uf_origem: '', uf_destino: '', tipo_carga: '', eixos: '', valor_minimo: '' };
const imediata = (c: Carga) => c.modalidade === 'Aceite imediato';
const POR_VEZ = 50; // quantas o servidor manda sem `limite`
const MAXIMO = 500; // e o máximo dele: além disso, só com filtro
const quemFecha = (c: Carga) => (imediata(c) ? 'Primeiro leva' : 'Empresa escolhe');

const quantas = (n: number, cheia: boolean) => (cheia ? `${n} Cargas ou mais` : n === 1 ? '1 Carga' : `${n} Cargas`);

/** Mural (#93, #127): as Cargas abertas a Candidatura ou a Aceite imediato, de todas as Empresas. O valor vem primeiro. */
export default function Mural() {
  const [cargas, setCargas] = useState<Carga[]>();
  const [erro, setErro] = useState('');
  const [filtrando, setFiltrando] = useState(false);
  const [filtros, setFiltros] = useState(NENHUM); // o que está nos campos
  const [ligados, setLigados] = useState(NENHUM); // o que a lista usa: digitar não busca, e voltar para a tela não apaga
  const [limite, setLimite] = useState(POR_VEZ);
  const [cheia, setCheia] = useState(false); // a lista veio até o limite: pode haver mais
  const [achadas, setAchadas] = useState(''); // quantas o filtro achou: o leitor de tela lê quando muda
  const vez = useRef(0); // vale só a resposta do último pedido
  const botaoDosFiltros = useRef<ComponentRef<typeof View>>(null);
  const comFiltro = Object.values(ligados).some(Boolean);

  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const lidas = await chamar('rota.frete.carga.mural', Object.fromEntries(Object.entries({ ...ligados, valor_minimo: dinheiro(ligados.valor_minimo), limite: limite > POR_VEZ && limite }).filter(([, v]) => v)));
      if (minha !== vez.current) return;
      const veioCheia = lidas.length >= limite;
      setCargas(lidas);
      setCheia(veioCheia);
      setAchadas(!comFiltro ? '' : !lidas.length ? 'Nenhuma Carga no Mural com esses filtros.' : `${quantas(lidas.length, veioCheia)} com esses filtros`);
      setErro('');
    } catch (motivo) {
      if (minha === vez.current) setErro(porque(motivo));
    }
  }, [ligados, comFiltro, limite]);
  useAoVoltar(ler);

  const mudar = (campo: keyof typeof NENHUM) => (valor: string) => setFiltros({ ...filtros, [campo]: campo.startsWith('uf') ? valor.toUpperCase() : valor });
  const filtrar = (novos: typeof NENHUM) => {
    setAchadas(''); // o mesmo número de antes também é lido de novo
    setLimite(POR_VEZ);
    setLigados({ ...novos });
  };
  const limpar = () => {
    setFiltros(NENHUM);
    filtrar(NENHUM);
    // O botão some ao ser tocado. Na web, sem isto, quem usa o teclado voltaria ao começo da página.
    (botaoDosFiltros.current as unknown as HTMLElement | null)?.querySelector?.<HTMLElement>('[role="button"]')?.focus();
  };
  const primeira = cargas?.[0];
  const fala = primeira && `${quantas(cargas.length, cheia)} no Mural. A primeira: ${primeira.valor_anuncio}. ${primeira.origem} para ${primeira.destino}. ${toneladas(primeira.peso_kg)}.`;
  // Com o Frete desligado, só o aviso.
  if (!cargas && erro === FECHADO) return <Tela><Chamada titulo="Mural" /><Aviso texto={erro} /></Tela>;
  return (
    <Tela>
      <Chamada titulo="Mural" sub="Cargas abertas. Todas com o valor no anúncio." fala={fala}>
        <Texto apoio>Primeiro leva: quem aceitar primeiro fecha. Empresa escolhe: você se candidata, e ela decide.</Texto>
      </Chamada>
      <View style={[e.entre, { justifyContent: 'flex-start' }]}>
        <View ref={botaoDosFiltros}>
          <Botao e={botoes} secundario icone="search" texto={filtrando ? 'Esconder os filtros' : 'Filtros'} acao={() => setFiltrando(!filtrando)} />
        </View>
        {comFiltro && <Botao e={botoes} secundario icone="x" texto="Limpar filtros" acao={limpar} />}
        <Text role="status" aria-live="polite" style={e.forte}>{achadas}</Text>
      </View>
      {filtrando && (
        <Placa titulo="Filtros">
          <Campo e={botoes} rotulo="UF da coleta" valor={filtros.uf_origem} mudar={mudar('uf_origem')} maxLength={2} />
          <Campo e={botoes} rotulo="UF da entrega" valor={filtros.uf_destino} mudar={mudar('uf_destino')} maxLength={2} />
          <Escolha e={daEscolha} rotulo="Tipo de carga" opcoes={TODOS} valor={filtros.tipo_carga} mudar={mudar('tipo_carga')} />
          <Campo e={botoes} rotulo="Eixos" valor={filtros.eixos} mudar={mudar('eixos')} keyboardType="number-pad" />
          <Campo e={botoes} rotulo="Valor mínimo (R$)" formato="dinheiro" valor={filtros.valor_minimo} mudar={mudar('valor_minimo')} />
          <Botao e={botoes} texto="Filtrar" acao={() => filtrar(filtros)} />
        </Placa>
      )}
      <Aviso texto={erro} />
      {!cargas && !erro && <Carregando oque="Buscando Cargas"><Placa><OssoLinhas n={4} selo /></Placa></Carregando>}
      {!cargas && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={ler} />}
      {cargas?.length === 0 && (comFiltro ? <Vazio titulo="Tire um filtro ou limpe todos" texto="Assim aparecem as outras Cargas abertas." /> : <Vazio titulo="Nenhuma Carga no Mural agora" texto="As Cargas aparecem aqui assim que uma Empresa publica." />)}
      {!!cargas?.length && <Placa><Lista>{cargas.map((c) => <NoMural key={c.name} c={c} />)}</Lista></Placa>}
      {cheia && limite < MAXIMO && <Botao e={botoes} secundario texto="Ver mais Cargas" acao={() => setLimite(limite + POR_VEZ)} />}
    </Tela>
  );
}

/** Uma Carga: no celular, uma embaixo da outra; no computador, em colunas. */
function NoMural({ c }: { c: Carga }) {
  const largo = useLargo();
  const [valor, imposto] = doAnuncio(c);
  return (
    <Link href={{ pathname: '/frete/carga', params: { c: c.name } }} asChild>
      <Pressable role="link" aria-label={`${c.valor_anuncio}. ${c.origem} para ${c.destino}. Coleta de ${quando(c.coleta_inicio)} até ${quando(c.coleta_fim)}. ${quemFecha(c)}.`}>
        <View role="article" style={[estilo.carga, largo && estilo.larga]}>
          <View style={largo && { width: 210 }}>
            <Valor naLista>{valor}</Valor>
            <Text style={e.apoio}>{imposto}</Text>
            {!c.aceita_dividir && <Text style={e.apoio}>Piso conferido</Text>}
          </View>
          <View style={largo && e.encolhe}>
            <Text style={e.forte}>{`${c.origem} para ${c.destino}`}</Text>
            <Text style={e.apoio}>{`${toneladas(c.peso_kg)} de ${c.produto}, ${c.tipo_carga}.`}</Text>
            <Text style={e.apoio}>{`${c.veiculo_exigido} (${c.eixos} eixos).${c.aceita_dividir ? ' Aceita dividir o caminhão com outra carga.' : ''}`}</Text>
          </View>
          <View style={largo && e.encolhe}>
            <Text style={e.apoio}>{`Coleta de ${quando(c.coleta_inicio)} até ${quando(c.coleta_fim)}.`}</Text>
            <Text style={e.apoio}>{c.teste ? `${c.empresa_nome}: ${c.teste.situacao}` : c.empresa_nome}</Text>
          </View>
          <Selo texto={quemFecha(c)} tom="neutro" icone={imediata(c) ? 'timer' : 'users'} />
        </View>
      </Pressable>
    </Link>
  );
}

const estilo = StyleSheet.create({
  carga: { gap: 8, minHeight: alvo.minimo },
  larga: { flexDirection: 'row', alignItems: 'center', gap: 24 },
});
