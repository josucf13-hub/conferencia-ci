// Minhas notas (#67), no desenho aprovado: as Notas do mês, a busca e o ZIP do mês para o contador. Os arquivos de
// cada Nota (DACTE, DAMDFE, XML) e a trava legal ficam na tela da Nota (src/nota/arquivos.tsx).
import { useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';

import { chamar } from '../api';
import { compartilhar } from '../compartilhar';
import { dia } from '../data';
import { NoAparelho } from '../no-aparelho';
import { guardadas, guardarAutorizadas } from '../guardadas';
import { Carregando, Osso, OssoNotas, OssoTabela } from '../carregando';
import { Botao } from '../componentes';
import { Icone } from '../icone';
import { Aviso, BotaoLink, botoes, e, CartoesDeNota, LinhaNota, LinhaDoTempo, Placa, real, TabelaDeNotas, Tela, Texto, Titulo, useLargo, type ListaDeNotas, type ResumoDaNota } from '../pecas';
import { anima, cor } from '../tema';
import { porque } from '../mensagem';
import { lembrarNotas } from '../nota/carregando';

const API = '/api/method/rota.emissor';
const MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];
const mesAtual = () => dia().slice(0, 7);
const andar = (mes: string, passo: number) => {
  const [a, m] = mes.split('-').map(Number);
  const d = new Date(Date.UTC(a, m - 1 + passo, 1));
  return d.toISOString().slice(0, 7);
};
const nomeDoMes = (mes: string) => `${MESES[Number(mes.slice(5)) - 1]} de ${mes.slice(0, 4)}`;
const titulo = (t: string) => t[0].toUpperCase() + t.slice(1);
// Os filtros do computador: a chave é a de `por_situacao` (rota/emissor/notas.py).
const FILTROS = [['', 'Todas'], ['autorizadas', 'Autorizadas'], ['rascunhos', 'Rascunhos'], ['recusadas', 'Recusadas'], ['na_nff', 'Na Nota Fiscal Fácil'], ['encerradas', 'Encerradas'], ['canceladas', 'Canceladas']] as const;

export default function Notas() {
  // O menu do computador abre os rascunhos de qualquer mês.
  const { situacao: doMenu } = useLocalSearchParams<{ situacao?: string }>();
  const [lista, setLista] = useState<ListaDeNotas>();
  const [mes, setMes] = useState(doMenu ? '' : mesAtual()); // vazio: todos os meses
  const [situacao, setSituacao] = useState(doMenu ?? '');
  const largo = useLargo();
  const [busca, setBusca] = useState('');
  const [termo, setTermo] = useState(''); // a busca que já foi ao servidor
  const [aviso, setAviso] = useState('');
  const [erro, setErro] = useState('');
  const [semLista, setSemLista] = useState(false);
  const [noAparelho, setNoAparelho] = useState<ResumoDaNota[]>([]); // as Notas que abrem sem internet
  const [vez, setVez] = useState(0);
  const [maisUma, setMaisUma] = useState(false);

  useEffect(() => {
    setSituacao(doMenu ?? '');
    setMes(doMenu ? '' : mesAtual());
  }, [doMenu]);
  useEffect(() => {
    const espera = setTimeout(() => setTermo(busca.trim()), 300);
    return () => clearTimeout(espera);
  }, [busca]);

  const pedir = (inicio: number): Promise<ListaDeNotas> => {
    const partes = Object.entries({ mes, busca: termo, situacao, inicio: inicio ? String(inicio) : '' }).filter(([, v]) => v);
    return chamar(`rota.emissor.notas.listar${partes.length ? '?' : ''}${partes.map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&')}`);
  };
  useEffect(() => setLista(undefined), [mes, vez]);
  useEffect(() => {
    let vivo = true; // a resposta de um mês ou busca que já mudou não entra
    setSemLista(false);
    pedir(0).then(
      (lida: ListaDeNotas) => {
        if (vivo) setLista(lida);
        lembrarNotas(lida.notas);
        guardarAutorizadas(lida.notas).catch(() => undefined);
      },
      () => {
        if (vivo) setSemLista(true);
        guardadas().then((g) => vivo && setNoAparelho(g), () => undefined);
      },
    );
    return () => {
      vivo = false;
    };
  }, [mes, termo, situacao, vez]);
  const verMais = async () => {
    if (!lista) return;
    setMaisUma(true);
    setErro('');
    try {
      const lida = await pedir(lista.notas.length);
      // Só emenda se a lista na tela ainda é a que pediu mais.
      setLista((agora) => (agora === lista ? { ...lida, notas: [...lista.notas, ...lida.notas.filter((n) => !lista.notas.some((v) => v.name === n.name))] } : agora));
    } catch (x) {
      setErro(porque(x));
    } finally {
      setMaisUma(false);
    }
  };

  const zip = async () => {
    setErro('');
    setAviso('');
    try {
      if ((await compartilhar(`${API}.notas.zip_do_mes?mes=${encodeURIComponent(mes)}`, `notas-${mes}.zip`, 'application/zip')) === 'baixado')
        setAviso(`notas-${mes}.zip baixado.`);
    } catch (x) {
      setErro(porque(x));
    }
  };

  const notas = lista?.notas;
  const futuro = !mes || mes >= mesAtual();
  const nomeDaVez = mes ? nomeDoMes(mes) : 'todos os meses';
  const meses = (
    <View style={[e.entre, { flexWrap: 'nowrap' }]}>
      <Pressable role="button" aria-label="Mês anterior" onPress={() => setMes(mes ? andar(mes, -1) : mesAtual())} style={mesBotao}>
        <Icone nome="chevron-left" cor={cor.tinta} />
      </Pressable>
      <Text role="heading" aria-level={2} aria-live="polite" style={largo ? e.forte : [e.tituloPlaca, e.encolhe, { textAlign: 'center' }]}>
        {titulo(nomeDaVez)}
      </Text>
      <Pressable
        role="button"
        aria-label="Mês seguinte"
        aria-disabled={futuro}
        disabled={futuro}
        onPress={() => setMes(andar(mes, 1))}
        style={[mesBotao, futuro && { opacity: 0.4 }]}
      >
        <Icone nome="chevron-right" cor={cor.tinta} />
      </Pressable>
    </View>
  );
  const procurar = (
    <View style={[botoes.entrada, { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 0 }, largo && { width: 280, minHeight: 48 }]}>
      <Icone nome="search" cor={cor.tinta2} />
      <TextInput
        aria-label="Procurar"
        placeholder={largo ? 'Cidade ou cliente' : 'Cidade, remetente ou número'}
        placeholderTextColor={cor.tinta2}
        value={busca}
        onChangeText={setBusca}
        style={[botoes.texto, { flex: 1, minWidth: 0, minHeight: 48 }]}
      />
    </View>
  );
  const vazia = (
    <>
      {lista?.quantas ? null : <Text role="heading" aria-level={2} style={e.tituloPlaca}>{futuro ? 'Nenhuma Nota ainda' : `Nenhuma Nota em ${nomeDaVez}`}</Text>}
      <Texto apoio>{!lista?.quantas ? 'Tenha a DANFE à mão para criar uma. Ela vem com a mercadoria.' : termo ? 'Nenhuma nota com essa busca.' : 'Nenhuma Nota assim neste período.'}</Texto>
      {lista?.quantas && termo ? <Botao e={botoes} secundario texto="Limpar a busca" acao={() => setBusca('')} /> : null}
    </>
  );
  const faltam = lista ? lista.achadas - lista.notas.length : 0;
  const mais = faltam > 0 ? <Botao e={botoes} secundario ocupado={maisUma} texto={`Ver mais ${Math.min(faltam, 30)}`} acao={verMais} /> : null;

  const buscando = !lista && !semLista;
  return (
    <Tela>
      <View style={[e.entre, largo && { minHeight: 56, alignContent: 'center' }]}>
        <Titulo>Notas</Titulo>
        {largo ? (
          <>
            {meses}
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, marginLeft: 'auto' }}>
              {procurar}
              {mes && lista?.autorizadas ? <Botao e={botoes} secundario icone="download" texto="Baixar o mês" acao={zip} /> : null}
            </View>
          </>
        ) : (
          <BotaoLink href="/nota" icone="plus" texto="Criar nota" />
        )}
      </View>
      <Aviso texto={erro} />
      <Aviso texto={aviso} tom="ok" />
      {largo ? null : meses}
      {!largo && (buscando || lista?.quantas || busca) ? (
        <View style={botoes.campo}>
          <Text style={botoes.rotulo}>Procurar</Text>
          {procurar}
        </View>
      ) : null}
      {semLista ? (
        <>
        <Placa titulo="Não conseguimos buscar as Notas">
          <Texto apoio>Nenhuma Nota foi perdida. Espere um minuto e tente de novo.</Texto>
          <Botao e={botoes} secundario texto="Tentar de novo" acao={() => setVez(vez + 1)} />
        </Placa>
        <NoAparelho notas={noAparelho} />
        </>
      ) : largo ? (
        <View style={{ gap: 24 }}>
          {!lista || lista.quantas ? (
            <View role="group" aria-label="Mostrar" style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 2 }}>
              {FILTROS.map(([chave, nome]) => {
                const quantas = chave ? lista?.por_situacao[chave] : lista?.quantas;
                const marcado = situacao === chave;
                return (
                  <Pressable key={nome} role="button" aria-pressed={marcado} aria-label={lista ? `${nome}, ${quantas}` : nome} onPress={() => setSituacao(chave)} style={[chip, marcado && { backgroundColor: cor.tinta }]}>
                    <Text style={[e.texto, { color: marcado ? cor.fundo : cor.tinta2 }, marcado && { fontWeight: '700' }]}>{nome}</Text>
                    <Text style={{ fontSize: 14, color: marcado ? cor.fundo : cor.tinta2 }}>{lista ? quantas : '\u2007'}</Text>
                  </Pressable>
                );
              })}
              {lista ? (
                <Text style={[e.apoio, { marginLeft: 'auto' }]}>
                  <Text style={e.forte}>{real(lista.valor_autorizado)}</Text>
                  {` em ${lista.autorizadas} ${lista.autorizadas === 1 ? 'Nota' : 'Notas'}`}
                </Text>
              ) : <View style={{ marginLeft: 'auto' }}><Osso l={180} /></View>}
            </View>
          ) : null}
          {!lista ? (
            <Carregando oque="Buscando as suas Notas" vao={0}><TabelaDeNotas notas={[]} /><OssoTabela n={6} /></Carregando>
          ) : lista.notas.length ? <View style={anima.surge}><TabelaDeNotas notas={lista.notas} /></View> : vazia}
          {mais ? <View style={{ alignSelf: 'center' }}>{mais}</View> : null}
        </View>
      ) : (
        <View style={{ gap: 12 }}>
          {notas === undefined ? (
            <Carregando oque="Buscando as suas Notas" vao={12}><Osso l="70%" /><OssoNotas n={4} /></Carregando>
          ) : (
            <>
              {lista?.quantas ? (
                <Text style={e.apoio}>
                  <Text style={e.forte}>{`${lista.quantas} ${lista.quantas === 1 ? 'nota' : 'notas'}`}</Text>
                  {/* Com uma só, o valor já está no cartão. */}
                  {lista.quantas > 1 ? `, ${lista.autorizadas} ${lista.autorizadas === 1 ? 'autorizada' : 'autorizadas'}: ${real(lista.valor_autorizado)}` : ''}
                </Text>
              ) : null}
              {notas.length ? <View style={anima.surge}><CartoesDeNota>{notas.map((n) => <LinhaNota key={n.name} nota={n} />)}</CartoesDeNota></View> : <Placa>{vazia}</Placa>}
              {mais}
            </>
          )}
        </View>
      )}
      {/* Sem Nota no mês não há o que baixar nem procurar: a tela explica o que vai aparecer aqui. */}
      {largo && lista?.quantas ? null : mes && lista?.quantas ? (
        <View style={{ gap: 8 }}>
          <Botao e={botoes} secundario icone="download" texto="Baixar o mês para o contador" acao={zip} />
          <Texto apoio>Os XML com protocolo de todas as notas autorizadas em {nomeDoMes(mes)}, num ZIP.</Texto>
        </View>
      ) : lista && !lista.quantas && !semLista ? (
        <Placa titulo="O que vai aparecer aqui">
          <LinhaDoTempo
            passos={[
              { titulo: 'Rascunho', sub: 'Você está preenchendo. Ainda não é documento.', estado: 'depois' },
              { titulo: 'Autorizada', sub: 'O caminhão pode sair.', estado: 'depois' },
              { titulo: 'Encerrada', sub: 'Você descarregou.', estado: 'depois' },
            ]}
          />
          <Texto apoio>No fim do mês, você baixa tudo de uma vez para o contador.</Texto>
        </Placa>
      ) : null}
    </Tela>
  );
}

// Seta do mês só com o ícone, como no protótipo, com alvo de 48 por 48.
const chip = { flexDirection: 'row', alignItems: 'center', gap: 6, minHeight: 48, paddingHorizontal: 12, borderRadius: 999 } as const;
const mesBotao = { width: 48, height: 48, alignItems: 'center', justifyContent: 'center' } as const;
