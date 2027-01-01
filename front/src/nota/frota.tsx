// Antes de criar a Nota: na Empresa, o caminhão, o motorista e os reboques da frota (#61, #87); para todos, a Nota
// anterior com o MDF-e aberto, encerrada antes de criar outra.
import { useEffect, useRef, useState } from 'react';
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
    const daFrota = (m: Minha) => {
      setFrota(Object.fromEntries((m.veiculos ?? []).filter((v) => v.tipo === 'Tração').map((v) => [v.name, br.placa(v.placa)])));
      setImplementos(Object.fromEntries((m.veiculos ?? []).filter((v) => v.tipo === 'Reboque').map((v) => [v.name, br.placa(v.placa)])));
      setMotoristas(Object.fromEntries((m.motoristas ?? []).map((o) => [o.name, o.nome])));
    };
    const doCaminhoneiro = async () => {
      const { veiculos }: Minha = (await chamar('rota.nucleo.cadastro.meu_cadastro')) ?? {};
      if ((veiculos ?? []).filter((v) => v.tipo === 'Tração').length < 2) return setAbertas(await chamar(`${EVENTOS}.mdfe_abertos`));
      // Com 2 ou 3 caminhões ele escolhe o da viagem e quem dirige (#112); os reboques já vêm marcados, como com um caminhão só.
      const { motoristas }: Minha = await chamar('rota.nucleo.motorista.da_frota');
      daFrota({ veiculos, motoristas: [{ name: '', nome: 'Eu dirijo' }, ...(motoristas ?? [])] });
      setReboques(veiculos!.filter((v) => v.tipo === 'Reboque').map((v) => v.name));
    };
    chamar('rota.nucleo.empresa.minha')
      .then((m: Minha) => (m?.empresa ? daFrota(m) : reaberta ? undefined : doCaminhoneiro()))
      .catch(() => setAbertas([]))
      .finally(() => setConferido(true));
  }, [nome, reaberta]);

  // Na Empresa, só o caminhão escolhido mostra a viagem aberta; os outros seguem sem aviso (#61).
  const escolhido = useRef('');
  const escolherCaminhao = (veiculo: string) => {
    f.setCampos({ ...f.campos, veiculo });
    escolhido.current = veiculo;
    const mostrar = (lista: Aberta[]) => escolhido.current === veiculo && setAbertas(lista); // a resposta atrasada é de outro caminhão
    chamar(`${EVENTOS}.mdfe_abertos?veiculo=${encodeURIComponent(veiculo)}`).then(mostrar, () => mostrar([]));
  };

  const encerrarAnterior = (anterior: Aberta) =>
    agir(async () => {
      await chamar(`${EVENTOS}.encerrar`, { nota: anterior.name }, await assinatura('Encerrar', anterior.name));
      setAbertas((lista) => lista.filter((a) => a.name !== anterior.name));
    });

  const temFrota = Object.keys(frota).length > 0;
  return {
    abertas, setAbertas, conferido, frota, implementos, motoristas, reboques, setReboques, temFrota, escolherCaminhao, encerrarAnterior,
    // Os reboques vão no corpo da Nota da Empresa; na preparada para o TAC, são os dele.
    doCorpo: temFrota && !nota?.tac_documento ? { reboques: reboques.map((reboque) => ({ reboque })) } : {},
  };
}
export type Frota = ReturnType<typeof useFrota>;

export function Caminhao({ frota, f }: { frota: Frota; f: Formulario }) {
  const { escolha } = useEstilos();
  // O caminhão usado por último vem primeiro.
  const vez = (v: string) => (f.recentes.findIndex((r) => r.veiculo === v) + 1 || Infinity);
  const caminhoes = Object.fromEntries(Object.entries(frota.frota).sort(([a], [b]) => (vez(a) === vez(b) ? 0 : vez(a) - vez(b))));
  return (
    <Placa titulo="Caminhão">
      <Escolha e={escolha} rotulo="Qual caminhão da frota faz a viagem" opcoes={caminhoes} valor={f.campos.veiculo} mudar={frota.escolherCaminhao} />
      {Object.keys(frota.motoristas).length ? (
        <Escolha e={escolha} rotulo="Qual motorista da frota dirige" opcoes={frota.motoristas} valor={f.campos.motorista ?? ''} mudar={(motorista) => f.setCampos({ ...f.campos, motorista })} />
      ) : null}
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
