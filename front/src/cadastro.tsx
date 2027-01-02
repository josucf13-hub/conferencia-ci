// Tabelas e campos do cadastro do Emitente e do veículo, nas telas Documentos e Empresa (#87).
import { useEffect, useState } from 'react';
import { Text } from 'react-native';

import { chamar } from './api';
import { Escolhido } from './cidade';
import { Campo, Escolha, estilos } from './componentes';
import { Aviso } from './pecas';

export const TP_ROD = { '01': 'Truck', '02': 'Toco', '03': 'Cavalo mecânico', '04': 'Van', '05': 'Utilitário', '06': 'Outros' };
export const TP_CAR = { '00': 'Não se aplica', '01': 'Aberta', '02': 'Baú', '03': 'Graneleira', '04': 'Porta-contêiner', '05': 'Sider' };

/** A lista só abre no toque. `aberta`: já começa aberta; `fonte`: de onde o valor veio. */
export function EscolhaQueRecolhe({ mudar, aberta: comeca = false, fonte, ...props }: Parameters<typeof Escolha>[0] & { aberta?: boolean; fonte?: string }) {
  const [aberta, setAberta] = useState(comeca);
  if (!aberta) return <Escolhido rotulo={props.rotulo} texto={props.opcoes[props.valor ?? ''] && [props.opcoes[props.valor ?? ''], fonte].filter(Boolean).join(', ')} trocar={() => setAberta(true)} />;
  return <Escolha {...props} mudar={(v) => (setAberta(false), mudar(v))} />;
}

// Nada vem marcado: a pessoa toca no dela. O cavalo não tem carroceria, a do reboque é que conta.
export function TiposDoVeiculo<T extends Record<string, string>>({ veiculo, mudar }: { veiculo: T; mudar: (v: T) => void }) {
  return (
    <>
      {veiculo.tipo === 'Tração' && (
        <EscolhaQueRecolhe rotulo="Tipo do caminhão" opcoes={TP_ROD} valor={veiculo.tp_rod} mudar={(v) => mudar({ ...veiculo, tp_rod: v, tp_car: v === '03' ? '00' : veiculo.tp_car })} />
      )}
      <EscolhaQueRecolhe rotulo="Tipo da carroceria" opcoes={TP_CAR} valor={veiculo.tp_car} mudar={(v) => mudar({ ...veiculo, tp_car: v })} />
    </>
  );
}

// Códigos do CRT no XSD do CT-e 4.00.
export const REGIME = { '1': 'Simples Nacional', '2': 'Simples Nacional, excesso de sublimite', '3': 'Regime normal', '4': 'MEI' };
// Simples (CRT 1 e 2) a partir de 01/03/2027: NT CT-e 2026.005 v1.02 (rota/emissor/tributos.py).
export const SIMPLES = ['aliquota_simples', 'aliquota_ibs_simples', 'aliquota_cbs_simples'] as const;
export const CAMPOS_SIMPLES = ['regime_regular_ibscbs', ...SIMPLES];
const REGIME_IBSCBS = { '0': 'Não, recolho o IBS e a CBS pelo Simples', '1': 'Sim, optei pelo regime regular do IBS e da CBS' };

// Simples (CRT 1 ou 2): opção pelo regime regular do IBS e da CBS e, sem ela, as alíquotas efetivas do Simples.
// O autônomo pode optar pelo IBS e pela CBS (LC 214/2025, art. 26, § 1º, V); a dispensa de CNPJ é do Ato Conjunto RFB/CGIBS 8/2026.
const OPCAO_DO_AUTONOMO = { '0': 'Não optei', '1': 'Sim, optei' };
export function OpcaoDoAutonomo(props: { dados: Record<string, string>; mudar: (d: Record<string, string>) => void }) {
  const { dados, mudar } = props;
  return (
    <>
      <Escolha rotulo="Você optou por recolher o IBS e a CBS?" opcoes={OPCAO_DO_AUTONOMO} valor={dados.regime_regular_ibscbs || '0'} mudar={(v) => mudar({ ...dados, regime_regular_ibscbs: v })} />
      <Text style={estilos.ajuda}>Quase nenhum autônomo opta. Quem não opta não paga esses dois impostos e fica dispensado de ter CNPJ até 31/12/2028.</Text>
    </>
  );
}

export function RegimeDoSimples(props: { dados: Record<string, string>; mudar: (d: Record<string, string>) => void }) {
  const { dados, mudar } = props;
  // Resolução CGSN 140/2018, arts. 106 e 106-C, com efeitos a partir de 01/01/2027; LC 123/2006, art. 18-F.
  if (dados.regime === '4') return <Text style={estilos.ajuda}>A partir de 01/01/2027, o MEI emite nota em todo frete. A regra do Simples só abre exceção para consumidor final pessoa física. O limite do MEI caminhoneiro é de R$ 251.600 por ano.</Text>;
  if (!['1', '2'].includes(dados.regime)) return null;
  return (
    <>
      <Campo rotulo="Alíquota efetiva do Simples (%)" formato="percentual" ajuda="Vai na NFS-e do frete dentro da cidade. Peça ao seu contador. Em branco, o app põe 6%, a menor do Anexo III." valor={dados.aliquota_simples} mudar={(v) => mudar({ ...dados, aliquota_simples: v })} />
      <Escolha rotulo="Optou pelo regime regular do IBS e da CBS?" opcoes={REGIME_IBSCBS} valor={dados.regime_regular_ibscbs || '0'} mudar={(v) => mudar({ ...dados, regime_regular_ibscbs: v })} />
      {dados.regime_regular_ibscbs !== '1' && (
        <>
          <Text style={estilos.ajuda}>A partir de 01/03/2027 o CT-e informa a alíquota efetiva do Simples. Peça o número do mês ao seu contador. Até lá, pode deixar em branco.</Text>
          {dados.regime === '1' && <Campo rotulo="Alíquota efetiva do IBS no Simples (%)" formato="percentual" valor={dados.aliquota_ibs_simples} mudar={(v) => mudar({ ...dados, aliquota_ibs_simples: v })} />}
          <Campo rotulo="Alíquota efetiva da CBS no Simples (%)" formato="percentual" valor={dados.aliquota_cbs_simples} mudar={(v) => mudar({ ...dados, aliquota_cbs_simples: v })} />
        </>
      )}
    </>
  );
}

/** A alíquota que o servidor guarda como 0 é a que ninguém informou: o campo abre vazio. */
export const semZero = (dados: Record<string, string>) => ({ ...dados, ...Object.fromEntries(SIMPLES.filter((c) => !Number(dados[c])).map((c) => [c, ''])) });

/** O aviso da inscrição estadual que não fecha com a regra do estado, pela regra do servidor. Não trava. */
export function AvisoDaInscricao({ uf, ie }: { uf?: string; ie?: string }) {
  const [aviso, setAviso] = useState('');
  useEffect(() => {
    setAviso('');
    if (!uf || !ie) return;
    let vale = true;
    const espera = setTimeout(() => {
      chamar(`rota.nucleo.certificado.conferir_inscricao?${new URLSearchParams({ uf, ie })}`).then((r) => vale && setAviso(r?.aviso ?? ''), () => undefined);
    }, 800); // a pessoa parou de digitar
    return () => {
      vale = false;
      clearTimeout(espera);
    };
  }, [uf, ie]);
  return <Aviso tom="aviso" texto={aviso} />;
}

export function doSimples(dados: Record<string, string>) {
  return {
    regime_regular_ibscbs: Number(dados.regime_regular_ibscbs || 0),
    ...Object.fromEntries(SIMPLES.map((c) => [c, Number(String(dados[c] ?? '').replace(',', '.'))])),
  };
}

export const comFrete = () => !!(globalThis as { rota?: { frete?: boolean } }).rota?.frete;
/** Quem leva a carga diz a capacidade: o reboque sempre, pela Nota; o caminhão que não é cavalo (03), só com o Frete ligado, que calcula a Estadia por ela. */
export const levaCarga = (v: { tipo?: unknown; tp_rod?: unknown }) => v.tipo === 'Reboque' || Boolean(comFrete() && v.tp_rod && v.tp_rod !== '03');
