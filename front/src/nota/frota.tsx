// Antes de criar a Nota: na Empresa, o caminhão, o motorista e os reboques da frota (#61, #87); para todos, a Nota
// anterior com o MDF-e aberto, encerrada antes de criar outra.
import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../api';
import { assinatura } from '../aparelho';
import { Botao, Escolha } from '../componentes';
import { BotaoLink, Marcar, Segurar } from '../pecas';
import { EVENTOS, Placa, useEstilos, type Aberta, type Agir, type Nota } from './comum';
import type { Formulario } from './formulario';
import * as br from '../formatos';

type Minha = { empresa?: unknown; veiculos?: { name: string; placa: string; tipo: string }[]; motoristas?: { name: string; nome: string }[] };

export function useFrota(nome: string | undefined, f: Formulario, agir: Agir, nota?: Nota) {
  const reaberta = Boolean(nome && nota?.empresa && !nota.tac_documento); // o rascunho da Empresa também escolhe o caminhão
  const [abertas, setAbertas] = useState<Aberta[]>([]); // Notas anteriores com MDF-e aberto, encerradas antes de criar outra
  const [frota, setFrota] = useState<Record<string, string>>({}); // Empresa: os caminhões (name: placa); o aviso é do escolhido (#61)
  const [implementos, setImplementos] = useState<Record<string, string>>({}); // Empresa: os reboques da frota (name: placa)
  const [motoristas, setMotoristas] = useState<Record<string, string>>({}); // Empresa: os motoristas da frota (name: nome)
  const [reboques, setReboques] = useState<string[]>([]); // os escolhidos para a viagem, até 3 (veicReboque do MDF-e)
  const [conferido, setConferido] = useState(Boolean(nome)); // nota nova: o formulário espera a consulta do MDF-e aberto

  useEffect(() => {
    if (nome && !reaberta) return;
    if (reaberta) setReboques((nota?.reboques ?? []).map((r) => r.reboque)); // os já guardados não se perdem no salvar
    chamar('rota.nucleo.empresa.minha')
      .then((m: Minha) =>
        m?.empresa
          ? (setFrota(Object.fromEntries((m.veiculos ?? []).filter((v) => v.tipo === 'Tração').map((v) => [v.name, br.placa(v.placa)]))),
            setImplementos(Object.fromEntries((m.veiculos ?? []).filter((v) => v.tipo === 'Reboque').map((v) => [v.name, br.placa(v.placa)]))),
            setMotoristas(Object.fromEntries((m.motoristas ?? []).map((o) => [o.name, o.nome]))), soUm(m))
          : reaberta ? undefined : chamar(`${EVENTOS}.mdfe_abertos`).then(setAbertas),
      )
      .catch(() => setAbertas([]))
      .finally(() => setConferido(true));
  }, [nome, reaberta]);

  const temFrota = Object.keys(frota).length > 0;
  const lerMotoristas = () => chamar('rota.nucleo.empresa.minha').then((m: Minha) => setMotoristas(Object.fromEntries((m?.motoristas ?? []).map((o) => [o.name, o.nome]))), () => undefined);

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

  const encerrarAnterior = (anterior: Aberta) =>
    agir(async () => {
      await chamar(`${EVENTOS}.encerrar`, { nota: anterior.name }, await assinatura('Encerrar', anterior.name));
      setAbertas((lista) => lista.filter((a) => a.name !== anterior.name));
    });

  return {
    abertas, setAbertas, conferido, frota, implementos, motoristas, reboques, setReboques, temFrota, lerMotoristas, escolherCaminhao, encerrarAnterior,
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

export function Caminhao({ frota, f }: { frota: Frota; f: Formulario }) {
  const { escolha } = useEstilos();
  // O caminhão usado por último vem primeiro.
  const vez = (v: string) => (f.recentes.findIndex((r) => r.veiculo === v) + 1 || Infinity);
  const caminhoes = Object.fromEntries(Object.entries(frota.frota).sort(([a], [b]) => (vez(a) === vez(b) ? 0 : vez(a) - vez(b))));
  return (
    <Placa titulo="Caminhão">
      <Escolha e={escolha} rotulo="Qual caminhão da frota faz a viagem" opcoes={caminhoes} valor={f.campos.veiculo} mudar={frota.escolherCaminhao} />
      {Object.keys(frota.motoristas).length ? (
        <Escolha e={escolha} rotulo="Qual motorista da frota dirige" opcoes={frota.motoristas} valor={f.campos.motorista} mudar={(motorista) => f.setCampos({ ...f.campos, motorista })} />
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
      {veiculo ? <Botao e={e} secundario texto="Escolher outro caminhão" acao={() => { frota.setAbertas([]); f.setCampos({ ...f.campos, veiculo: '' }); }} /> : null}
    </Placa>
  );
}
