// Depois de ler a DANFE, a tela pergunta só o que o servidor diz que falta (campos_com_erro). O resto fica em Ver tudo.
import { useState } from 'react';
import { Text } from 'react-native';

import { CampoBanco } from '../lista-oficial';
import { Caminho } from '../cidade';
import { Botao, Campo, Escolha } from '../componentes';
import { Aviso, Dados, Placa } from '../pecas';
import { APOLICE, AVISO_SEGURO, CARGA, CIOT, DATAS, PAGAMENTO, PERCURSO, PRAZO, SEGURO, TIPO_CARGA, TOMADOR, VALE_PEDAGIO } from './campos';
import { DE_QUEM_E_O_CIOT, Parcelas } from './ciot';
import { CamposDaParte, Linhas, useEstilos, type Agir, type Linha, type Nota, type Parte } from './comum';
import { estadosDe, ondeMarcar, OutrasEntregas } from './entregas';
import { CategoriaDoVeiculo, type Formulario } from './formulario';
import { Caminhao, type Frota } from './frota';
import { CteDaTransportadora, EU_GERENCIO, MdfeDaViagem, Trajeto } from './subcontratacao';

const AGENCIA: Linha = ['pagamento_agencia', 'Agência onde você recebe'];
// O que falta, em grupos com título: 14 campos numa placa só viram um paredão.
const VIAGEM = [...PERCURSO, ...CARGA, ...CIOT.filter(([c]) => c === 'distancia_km'), ...DATAS];
const PAGAMENTO_E_CIOT = [...CIOT.filter(([c]) => c !== 'distancia_km'), ...PRAZO, AGENCIA];
const SIMPLES = [...VIAGEM, ...PAGAMENTO_E_CIOT, ...APOLICE, ...VALE_PEDAGIO];
const EM_BLOCO = /^(nfes|percurso|toma|parcelas|pagamento_banco|vale_pedagio_categoria|(cte|mdfe)_transportadora|trecho|entregas.*|(remetente|destinatario|tomador|expedidor|recebedor)\..+)$/;
const DO_CAMINHAO = /^(veiculo|motorista|reboques)$/;
const SO_NO_MDFE = /^(ciot|ncm|pagamento|parcelas|segur|apolice|averbacao|vale_pedagio|cep_|percurso|viagem|distancia)/;

/** Se esta tela resolve alguma falta da Nota. O que é do cadastro (o RNTRC, o caminhão de quem não tem frota) se resolve em Documentos. */
export const temOQuePerguntar = (nota: Nota, temFrota = false) =>
  (nota.campos_com_erro ?? []).some(({ campo }) => EM_BLOCO.test(campo) || SIMPLES.some(([c]) => c === campo) || (temFrota && DO_CAMINHAO.test(campo)));
export const faltaCadastro = (nota: Nota) => (nota.campos_com_erro ?? []).some(({ campo }) => campo === 'cadastro' || DO_CAMINHAO.test(campo));

/** `naBarra`: no celular, Conferir fica na barra parada embaixo (app/nota.tsx). */
export function FaltaSoIsto({ f, nota, frota, agir, conferir, verTudo, naBarra }: { f: Formulario; nota: Nota; frota: Frota; agir: Agir; conferir: () => void; verTudo: () => void; naBarra: boolean }) {
  const { e, escolha } = useEstilos();
  const { campos } = f;
  const [doCte, setDoCte] = useState<Parte>({}); // o que o XML do CT-e da transportadora já respondeu
  const todas = (nota.campos_com_erro ?? []).map((x) => ondeMarcar(x.campo, f.entregas));
  // Enquanto a pessoa não diz que gerencia a viagem, o que só vai no MDF-e (CIOT, seguro) não se pergunta: pode ser o da transportadora.
  const semMdfe = todas.includes('mdfe_transportadora') && campos.mdfe_transportadora !== EU_GERENCIO;
  const faltam = new Set(todas.filter((c) => !(semMdfe && SO_NO_MDFE.test(c))));
  const tem = (padrao: RegExp) => [...faltam].some((c) => padrao.test(c));
  // O campo vazio já é a pergunta: o aviso em vermelho fica só no que veio preenchido e o servidor recusou.
  const valorDe = (campo: string) => {
    const [parte, dado] = campo.split('.');
    return campo === 'nfes' ? f.chaves : dado ? { remetente: f.remetente, destinatario: f.destinatario, tomador: f.tomador, expedidor: f.expedidor, recebedor: f.recebedor }[parte]?.[dado] : campos[campo];
  };
  const g = { ...f, erros: Object.fromEntries(Object.entries(f.erros).filter(([campo]) => valorDe(campo))) };
  const daParte = (parte: string) => [...faltam].filter((c) => c.startsWith(`${parte}.`)).map((c) => c.slice(parte.length + 1));
  const [viagem, pagamento, seguro, pedagio] = [VIAGEM, PAGAMENTO_E_CIOT, APOLICE, VALE_PEDAGIO].map((grupo) => grupo.filter(([c]) => faltam.has(c)));
  const remetente = daParte('remetente');
  const destinatario = daParte('destinatario');
  const tomador = daParte('tomador').filter((c) => !doCte[c]);
  const seguroDeQuem = f.subcontratado && tem(/^(segur|apolice)/); // o seguro pode ser da transportadora: a pessoa diz
  return (
    <>
      {faltam.has('cte_transportadora') ? <Placa titulo="CT-e da transportadora"><CteDaTransportadora f={g} agir={agir} aoLer={setDoCte} /></Placa> : null}
      {faltam.has('mdfe_transportadora') ? <MdfeDaViagem f={g} /> : null}
      {f.subcontratado && tomador.length ? <CamposDaParte f={g} titulo="Transportadora" parte="tomador" valor={f.tomador} setValor={f.setTomador} so={tomador} /> : null}
      {tem(/^(trecho|expedidor|recebedor)/) ? <Trajeto f={g} /> : null}
      {frota.temFrota && tem(DO_CAMINHAO) ? <Caminhao frota={frota} f={{ ...f, campos: { ...(nota.motorista ? { motorista: nota.motorista } : {}), ...campos } }} /> : null}
      {viagem.length || tem(/^(nfes|percurso|toma)$/) ? (
        <Placa titulo="Viagem e carga">
          {faltam.has('nfes') ? (
            <Campo e={e} rotulo="Chaves das NF-e (uma por linha)" formato="chaves" valor={f.chaves} mudar={(v) => (f.setChaves(v), f.corrigido('nfes'))} erro={g.erros.nfes} linhas />
          ) : null}
          {faltam.has('nfes') && !f.chaves.trim() ? <Campo e={e} rotulo="Carga sem NF-e, como uma mudança: descrição da carga" valor={campos.declaracao} mudar={f.mudar('declaracao')} /> : null}
          {faltam.has('toma') && !f.subcontratado ? <Escolha e={escolha} rotulo="Quem paga o frete (tomador)" opcoes={TOMADOR} valor={campos.toma} mudar={f.mudar('toma')} /> : null}
          <Linhas f={g} lista={viagem} />
          {faltam.has('percurso') ? (
            <Caminho e={e} {...estadosDe(f)} valor={campos.percurso} mudar={f.mudar('percurso')} erro={f.erros.percurso} />
          ) : null}
        </Placa>
      ) : null}
      {pagamento.length || tem(/^(parcelas|pagamento_banco)$/) ? (
        <Placa titulo="CIOT e pagamento">
          {faltam.has('ciot') ? <Text style={e.apoio}>{DE_QUEM_E_O_CIOT}</Text> : null}
          <Linhas f={g} lista={pagamento} />
          {faltam.has('pagamento_banco') ? <CampoBanco e={e} rotulo="Banco onde você recebe (nome ou número)" valor={campos.pagamento_banco} mudar={f.mudar('pagamento_banco')} /> : null}
          {faltam.has('parcelas') ? <Parcelas f={f} /> : null}
        </Placa>
      ) : null}
      {seguro.length || seguroDeQuem ? (
        <Placa titulo="Seguro da carga">
          {seguroDeQuem ? (
            <>
              <Escolha e={escolha} rotulo="Quem fez o seguro" opcoes={SEGURO} valor={campos.seguro_responsavel} mudar={f.mudar('seguro_responsavel')} />
              <Text style={e.texto}>{AVISO_SEGURO[campos.seguro_responsavel ?? '1']}</Text>
            </>
          ) : null}
          <Linhas f={g} lista={seguro} />
        </Placa>
      ) : null}
      {pedagio.length || faltam.has('vale_pedagio_categoria') ? (
        <Placa titulo="Vale-pedágio">
          <Linhas f={g} lista={pedagio} />
          {faltam.has('vale_pedagio_categoria') ? <CategoriaDoVeiculo f={f} /> : null}
        </Placa>
      ) : null}
      {remetente.length ? <CamposDaParte f={g} titulo="Remetente" parte="remetente" valor={f.remetente} setValor={f.setRemetente} aoTrocar={f.trocouParte('origem', 'cep_carga')} so={remetente} /> : null}
      {destinatario.length ? <CamposDaParte f={g} titulo="Destinatário" parte="destinatario" valor={f.destinatario} setValor={f.setDestinatario} aoTrocar={f.trocouParte('destino', 'cep_descarga')} so={destinatario} /> : null}
      {tem(/^entregas/) ? <OutrasEntregas f={f} nota={nota} agir={agir} /> : null}
      {f.cidade ? <Aviso tom="info" texto={f.cidade} /> : null}
      <Placa titulo="Já marcado">
        <Dados
          linhas={[
            ['Quem paga o frete', f.subcontratado ? 'A transportadora que contratou você' : TOMADOR[(campos.toma ?? '0') as keyof typeof TOMADOR] ?? ''],
            ...(f.subcontratado ? [['O seu trajeto', f.soUmTrecho ? 'Só um trecho' : 'O trajeto todo'] as [string, string]] : []),
            ['Tipo de carga', TIPO_CARGA[(campos.tipo_carga ?? '05') as keyof typeof TIPO_CARGA] ?? ''],
            // Com o MDF-e da transportadora, o seguro e o pagamento não vão na Nota dele.
            ...(semMdfe || campos.mdfe_transportadora === 'Sim' ? [] : [
              ...(seguroDeQuem ? [] : [['Quem fez o seguro', SEGURO[(campos.seguro_responsavel ?? '1') as keyof typeof SEGURO] ?? ''] as [string, string]]),
              ['Pagamento do frete', PAGAMENTO[(campos.pagamento_a_prazo ?? '0') as keyof typeof PAGAMENTO] ?? ''] as [string, string],
            ]),
          ]}
        />
      </Placa>
      {naBarra ? null : <Botao e={e} texto="Conferir" acao={conferir} />}
      <Botao e={e} texto="Ver tudo" acao={verTudo} secundario />
    </>
  );
}
