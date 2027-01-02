// Antes de criar a Nota: na Empresa, o caminhão, o motorista e os reboques da frota (#61, #87); para todos, a Nota
// anterior com o MDF-e aberto, encerrada antes de criar outra.
import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../api';
import { assinatura } from '../aparelho';
import { Botao, Campo, Escolha } from '../componentes';
import { achaNaBusca, MUITOS } from '../empresa/comum';
import { BotaoLink, Marcar, Segurar } from '../pecas';
import { ESPERA } from './emissao';
import { EVENTOS, Placa, useEstilos, type Aberta, type Agir, type Nota } from './comum';
import type { Formulario } from './formulario';
import * as br from '../formatos';

type Minha = { empresa?: unknown; veiculos?: { name: string; placa: string; tipo: string }[]; motoristas?: { name: string; nome: string; cpf?: string; celular?: string }[] };

export function useFrota(nome: string | undefined, f: Formulario, agir: Agir, nota?: Nota) {
  const reaberta = Boolean(nome && nota?.empresa && !nota.tac_documento); // o rascunho da Empresa também escolhe o caminhão
  const [abertas, setAbertas] = useState<Aberta[]>([]); // Notas anteriores com MDF-e aberto, encerradas antes de criar outra
  const [frota, setFrota] = useState<Record<string, string>>({}); // Empresa: os caminhões (name: placa); o aviso é do escolhido (#61)
  const [implementos, setImplementos] = useState<Record<string, string>>({}); // Empresa: os reboques da frota (name: placa)
  const [motoristas, setMotoristas] = useState<Record<string, string>>({}); // Empresa: os motoristas da frota (name: nome)
  const [numeros, setNumeros] = useState<Record<string, string>>({}); // o CPF e o celular de cada motorista, para procurar
  const [reboques, setReboques] = useState<string[]>([]); // os escolhidos para a viagem, até 3 (veicReboque do MDF-e)
  const [conferido, setConferido] = useState(Boolean(nome)); // nota nova: o formulário espera a consulta do MDF-e aberto

  function guardarMotoristas(m?: Minha) {
    setMotoristas(Object.fromEntries((m?.motoristas ?? []).map((o) => [o.name, o.nome])));
    setNumeros(Object.fromEntries((m?.motoristas ?? []).map((o) => [o.name, `${o.cpf ?? ''} ${o.celular ?? ''}`.replace(/[^\d ]/g, '')])));
  }

  useEffect(() => {
    if (nome && !reaberta) return;
    if (reaberta) setReboques((nota?.reboques ?? []).map((r) => r.reboque)); // os já guardados não se perdem no salvar
    chamar('rota.nucleo.empresa.minha')
      .then((m: Minha) =>
        m?.empresa
          ? (setFrota(Object.fromEntries((m.veiculos ?? []).filter((v) => v.tipo === 'Tração').map((v) => [v.name, br.placa(v.placa)]))),
            setImplementos(Object.fromEntries((m.veiculos ?? []).filter((v) => v.tipo === 'Reboque').map((v) => [v.name, br.placa(v.placa)]))),
            guardarMotoristas(m), soUm(m))
          : reaberta ? undefined : chamar(`${EVENTOS}.mdfe_abertos`).then(setAbertas),
      )
      .catch(() => setAbertas([]))
      .finally(() => setConferido(true));
  }, [nome, reaberta]);

  const temFrota = Object.keys(frota).length > 0;
  const lerMotoristas = () => chamar('rota.nucleo.empresa.minha').then(guardarMotoristas, () => undefined);

  // Na Empresa, só o caminhão escolhido mostra a viagem aberta; os outros seguem sem aviso (#61).
  const escolhido = useRef('');
  const escolherCaminhao = (veiculo: string) => {
    f.setCampos((c) => ({ ...c, veiculo }));
    escolhido.current = veiculo;
    const mostrar = (lista: Aberta[]) => escolhido.current === veiculo && setAbertas(lista); // a resposta atrasada é de outro caminhão
    chamar(`${EVENTOS}.mdfe_abertos?veiculo=${encodeURIComponent(veiculo)}`).then(mostrar, () => mostrar([]));
  };

  // Com um caminhão só e um motorista só, não há o que escolher.
  const soUm = ({ veiculos = [], motoristas: quem = [] }: Minha) => {
    const tracao = veiculos.filter((v) => v.tipo === 'Tração');
    if (reaberta) return;
    if (tracao.length === 1) escolherCaminhao(tracao[0].name);
    if (quem.length === 1) f.setCampos((c) => ({ ...c, motorista: quem[0].name }));
  };

  // O Descarreguei que ainda espera a SEFAZ: a viagem sai da lista sozinha quando a resposta chega.
  const esperando = abertas[0]?.situacao === 'Emitindo';
  const caminhao = f.campos.veiculo;
  useEffect(() => {
    if (!esperando) return;
    let saiu = false;
    const ler = () => chamar(`${EVENTOS}.mdfe_abertos${caminhao ? `?veiculo=${encodeURIComponent(caminhao)}` : ''}`).then((lista) => saiu || setAbertas(lista), () => undefined);
    const relogio = setInterval(ler, ESPERA);
    return () => {
      saiu = true;
      clearInterval(relogio);
    };
  }, [esperando, caminhao]);

  const encerrarAnterior = (anterior: Aberta) =>
    agir(async () => {
      await chamar(`${EVENTOS}.encerrar`, { nota: anterior.name }, await assinatura('Encerrar', anterior.name));
      setAbertas((lista) => lista.filter((a) => a.name !== anterior.name));
    });

  return {
    abertas, setAbertas, conferido, frota, implementos, motoristas, numeros, reboques, setReboques, temFrota, lerMotoristas, escolherCaminhao, encerrarAnterior,
    // Os reboques vão no corpo da Nota da Empresa; na preparada para o TAC, são os dele.
    doCorpo: temFrota && !nota?.tac_documento ? { reboques: reboques.map((reboque) => ({ reboque })) } : {},
  };
}
export type Frota = ReturnType<typeof useFrota>;

/** O caminhão e o motorista que a Nota guardada já tem: o formulário não os repete nos campos dele. */
export const daFrota = (nota?: Nota) => Object.fromEntries(Object.entries({ veiculo: nota?.veiculo, motorista: nota?.motorista }).filter((c): c is [string, string] => Boolean(c[1])));

/** A Nota manda cadastrar quem dirige; na volta, ele já aparece para escolher. */
function SemMotorista({ aoVoltar }: { aoVoltar: () => void }) {
  useFocusEffect(useCallback(() => aoVoltar(), []));
  return <BotaoLink push secundario icone="plus" href="/empresa?ver=motoristas" texto="Cadastrar quem dirige" />;
}

/** Quem foi nas últimas viagens vem primeiro. Com muitos, a lista mostra os primeiros e o resto se acha pelo nome. */
function DaFrota({ rotulo, procurar, opcoes, numeros = {}, recentes, valor, mudar }: { rotulo: string; procurar: string; opcoes: Record<string, string>; numeros?: Record<string, string>; recentes: (string | null)[]; valor?: string; mudar: (v: string) => void }) {
  const { e, escolha } = useEstilos();
  const [busca, setBusca] = useState('');
  const vez = ([nome]: [string, string]) => (recentes.indexOf(nome) + 1 || recentes.length + 1);
  const todos = Object.entries(opcoes).sort((a, b) => vez(a) - vez(b));
  const muitos = todos.length >= MUITOS;
  const achados = busca.trim() ? todos.filter(([nome, texto]) => achaNaBusca(busca, texto, numeros[nome])) : todos;
  const visiveis = achados.filter(([nome], i) => !muitos || i < MUITOS || nome === valor);
  const escondidos = achados.length - visiveis.length;
  return (
    <>
      {muitos ? <Campo e={e} rotulo={procurar} valor={busca} mudar={setBusca} autoCorrect={false} /> : null}
      {achados.length ? <Escolha e={escolha} rotulo={rotulo} opcoes={Object.fromEntries(visiveis)} valor={valor} mudar={mudar} /> : <Text style={e.texto}>Ninguém na lista com isso. Confira o que você digitou.</Text>}
      {escondidos ? <Text style={e.apoio}>{`Mais ${escondidos} na frota. Procure no campo acima.`}</Text> : null}
    </>
  );
}

export function Caminhao({ frota, f }: { frota: Frota; f: Formulario }) {
  return (
    <Placa titulo="Caminhão">
      <DaFrota rotulo="Qual caminhão da frota faz a viagem" procurar="Procurar pela placa" opcoes={frota.frota} recentes={f.recentes.map((r) => r.veiculo)} valor={f.campos.veiculo} mudar={frota.escolherCaminhao} />
      {Object.keys(frota.motoristas).length ? (
        <DaFrota rotulo="Qual motorista da frota dirige" procurar="Procurar motorista" opcoes={frota.motoristas} numeros={frota.numeros} recentes={f.recentes.map((r) => r.motorista)} valor={f.campos.motorista} mudar={(motorista) => f.setCampos({ ...f.campos, motorista })} />
      ) : (
        <SemMotorista aoVoltar={frota.lerMotoristas} />
      )}
      {Object.entries(frota.implementos).map(([nome, placa]) => {
        const marcado = frota.reboques.includes(nome);
        return (
          <Marcar key={nome} texto={`Reboque ${placa}`} marcado={marcado}
            mudar={() => frota.setReboques(marcado ? frota.reboques.filter((r) => r !== nome) : [...frota.reboques, nome].slice(0, 3))} />
        );
      })}
    </Placa>
  );
}

export function MdfeAberto({ frota, f }: { frota: Frota; f: Formulario }) {
  const { e } = useEstilos();
  const anterior = frota.abertas[0];
  const veiculo = f.campos.veiculo;
  const falta = anterior.proxima_coleta; // encerrar com coleta faltando pergunta antes, e quem pergunta é a Nota
  const outro = veiculo ? <Botao e={e} secundario texto="Escolher outro caminhão" acao={() => { frota.setAbertas([]); f.setCampos({ ...f.campos, veiculo: '' }); }} /> : null;
  if (anterior.situacao === 'Emitindo')
    return (
      <Placa titulo="Esperando a SEFAZ">
        <Text style={e.texto}>{`A viagem de ${anterior.origem_municipio ?? ''} para ${anterior.destino_municipio ?? ''} ainda espera a resposta da SEFAZ. Esta tela se atualiza sozinha.`}</Text>
        <BotaoLink secundario push href={{ pathname: '/nota', params: { nome: anterior.name } }} texto="Ver a Nota" />
        {outro}
      </Placa>
    );
  return (
    <Placa titulo={falta ? `Falta a coleta em ${falta}` : anterior.destino_municipio ? `Já descarregou em ${anterior.destino_municipio}?` : 'MDF-e aberto'}>
      <Text style={e.texto}>
        {`A nota de ${anterior.origem_municipio ?? ''} para ${anterior.destino_municipio ?? ''}${veiculo ? ` (caminhão ${frota.frota[veiculo]})` : ''} ainda tem o MDF-e aberto. ${falta ? 'Abra a Nota para coletar ou para encerrar a viagem sem essa coleta.' : 'Antes de criar outra, confirme que descarregou: o app encerra o MDF-e anterior.'}`}
      </Text>
      {falta ? null : (
        // Encerrar não se desfaz: segura 1 segundo (o leitor de tela ativa direto).
        <View style={{ marginBottom: 14 }}>
          <Segurar texto="Descarreguei" ajuda="Segure por 1 segundo para encerrar" acao={() => frota.encerrarAnterior(anterior)} />
        </View>
      )}
      <BotaoLink secundario={!falta} push href={{ pathname: '/nota', params: { nome: anterior.name } }} texto={falta ? 'Ver a Nota' : 'Ainda não, ver a Nota'} />
      {outro}
    </Placa>
  );
}
