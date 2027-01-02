// Várias entregas na mesma viagem (#57). A primeira é o próprio formulário; aqui ficam as outras, a divisão do frete e a
// escolha de um CT-e por entrega ou de um só, o Simplificado (Ajuste SINIEF 09/07, cl. 3ª-B).
import { useState } from 'react';
import { Text } from 'react-native';

import { CampoCidade } from '../cidade';
import { Botao, Campo, Escolha } from '../componentes';
import type { Conferencia, Leitura } from '../danfe';
import { emNumero, noCampo } from '../dinheiro';
import { Aviso, botoes, Dados, Lista, Placa as PlacaDaTela, real, Recolhido, Texto } from '../pecas';
import { completar } from '../preencher';
import { SIM_NAO, comoDigita, naCidade } from './campos';
import { CamposDaParte, LerDanfe, Placa, useEstilos, type Agir, type Linha, type Nota, type Parte } from './comum';
import type { Formulario } from './formulario';

export type Entrega = { mesmaColeta: boolean; remetente: Parte; destinatario: Parte; campos: Record<string, string> };
type Primeira = { campos: Record<string, string>; remetente: Parte; destinatario: Parte; chaves: string; ajuste: Record<string, string> };

export const NOVA: Entrega = { mesmaColeta: true, remetente: {}, destinatario: {}, campos: {} };
const NUMEROS = ['peso', 'valor_carga', 'distancia_km'];
const CARGA: Linha[] = [['valor_carga', 'Valor da carga', true], ['peso', 'Peso em kg', true], ['distancia_km', 'Distância em km', true]];
// O campo do formulário que guarda, na primeira entrega, o que nas outras fica na linha.
const NA_PRIMEIRA: Record<string, string> = {
  coleta_municipio: 'origem_municipio', coleta_uf: 'origem_uf', cep_coleta: 'cep_carga',
  descarga_municipio: 'destino_municipio', descarga_uf: 'destino_uf', cep_descarga: 'cep_descarga',
};

const ajustado = (de: Record<string, string>) =>
  de.valor_frete || de.ajuste_motivo ? { valor_frete: emNumero(de.valor_frete), ajuste_motivo: de.ajuste_motivo ?? '' } : {};
const numeros = (de: Record<string, string>) => Object.fromEntries(NUMEROS.map((c) => [c, emNumero(de[c])]));
const lista = (chaves = '') => chaves.split(/[\s,]+/).filter(Boolean).join(',');
const digitos = (v?: string | null) => (v ?? '').toUpperCase().replace(/[^0-9A-Z]/g, ''); // o CNPJ pode ter letras

/** Se a DANFE lida é de outra pessoa que não a do formulário. */
export const outro = (p: Parte, lido?: { documento?: string | null } | null) =>
  Boolean(p.documento && lido?.documento && digitos(p.documento) !== digitos(lido.documento));

/** As linhas de entrega do salvar. Com uma entrega só, a Nota não tem linha nenhuma. */
export function linhasDe(primeira: Primeira, outras: Entrega[]) {
  if (!outras.length) return [];
  const { campos, remetente, destinatario } = primeira;
  const coleta = { coleta_municipio: campos.origem_municipio, coleta_uf: campos.origem_uf, cep_coleta: campos.cep_carga };
  return [
    {
      remetente: remetente.documento ?? '', destinatario: destinatario.documento ?? '', nfes: lista(primeira.chaves), ...coleta,
      descarga_municipio: campos.destino_municipio, descarga_uf: campos.destino_uf, cep_descarga: campos.cep_descarga,
      ...numeros(campos), cte_transportadora: campos.cte_transportadora ?? '', ...ajustado(primeira.ajuste),
    },
    ...outras.map(({ mesmaColeta, campos: c, ...partes }) => ({
      remetente: (mesmaColeta ? remetente : partes.remetente).documento ?? '', destinatario: partes.destinatario.documento ?? '', nfes: lista(c.chaves),
      ...(mesmaColeta ? coleta : lugar(c, 'coleta', partes.remetente)), ...lugar(c, 'descarga', partes.destinatario),
      ...numeros(c), cte_transportadora: c.cte_transportadora ?? '', ...ajustado(c),
    })),
  ];
}

// A carga desce no endereço do destinatário, salvo se a pessoa disser outro; na coleta, o mesmo com o remetente.
function lugar(c: Record<string, string>, ponta: 'coleta' | 'descarga', parte: Parte): Record<string, string | undefined> {
  const outro = Boolean(c[`${ponta}_municipio`]);
  return {
    [`${ponta}_municipio`]: outro ? c[`${ponta}_municipio`] : parte.municipio, [`${ponta}_uf`]: outro ? c[`${ponta}_uf`] : parte.uf,
    [`cep_${ponta}`]: c[`cep_${ponta}`] || parte.cep,
  };
}

/** As pontas do caminho: as cargas sobem todas e descem na ordem das entregas, e a última descarga é o destino (nota.py, rota). */
export function estadosDe(f: Pick<Formulario, 'campos' | 'entregas'>) {
  const ufs = (ponta: 'coleta' | 'descarga') => f.entregas.map((x) => (ponta === 'coleta' && x.mesmaColeta ? '' : lugar(x.campos, ponta, ponta === 'coleta' ? x.remetente : x.destinatario)[`${ponta}_uf`] ?? ''));
  const descargas = [f.campos.destino_uf ?? '', ...ufs('descarga')];
  return { origem: f.campos.origem_uf, destino: descargas[descargas.length - 1], paradas: [...ufs('coleta'), ...descargas].filter(Boolean) };
}

/** Trocou a empresa de uma ponta: a cidade e o CEP que eram da anterior passam a ser os da nova. O que a pessoa escolheu fica. */
export function outraPonta(campos: Record<string, string>, [municipio, uf, cep]: string[], antes: Parte, nova: Parte) {
  return {
    ...campos,
    ...((campos[municipio] || '') === (antes.municipio || '') ? { [municipio]: nova.municipio ?? '', [uf]: nova.uf ?? '' } : {}),
    ...(digitos(campos[cep]) === digitos(antes.cep) ? { [cep]: nova.cep ?? '' } : {}),
  };
}

/** A Nota do servidor de volta ao formulário: o que é da primeira entrega e as outras. */
export function daNota(nota: Nota, antes: Entrega[]) {
  const linhas = (nota.entregas ?? []) as Record<string, string | number | null>[];
  if (linhas.length < 2) return undefined;
  const texto = (l: typeof linhas[number], c: string) => (NUMEROS.includes(c) || c === 'valor_frete' ? (l[c] ? noCampo(l[c]) : '') : String(l[c] ?? ''));
  const parte = (papel: string, doc: unknown) => nota.participantes.find((p) => p.papel === papel && p.documento === doc);
  const [um, ...resto] = linhas;
  // A entrega que já saiu num CT-e volta com o frete dela: o servidor não a divide de novo nem a deixa mudar.
  const saiu = (i: number) => nota.documentos.some((d) => d.tipo === 'CT-e' && Number(d.grupo) === i + 1 && ['Enviado', 'Autorizado', 'Cancelado', 'Encerrado'].includes(d.situacao));
  const doAjuste = (l: typeof um, i: number): Record<string, string> => (l.ajuste_motivo || saiu(i) ? { valor_frete: texto(l, 'valor_frete'), ajuste_motivo: texto(l, 'ajuste_motivo') } : {});
  return {
    campos: Object.fromEntries([...Object.entries(NA_PRIMEIRA), ...[...NUMEROS, 'cte_transportadora'].map((c) => [c, c])].map(([daqui, la]) => [la, texto(um, daqui)])),
    remetente: parte('Remetente', um.remetente), destinatario: parte('Destinatário', um.destinatario),
    chaves: lista(texto(um, 'nfes')).replaceAll(',', '\n'), ajuste: doAjuste(um, 0),
    outras: resto.map((l, i): Entrega => ({
      mesmaColeta: ['remetente', 'coleta_municipio', 'coleta_uf', 'cep_coleta'].every((c) => (l[c] ?? '') === (um[c] ?? '')),
      // Sem documento a parte não volta do servidor: fica a que a pessoa digitou.
      remetente: parte('Remetente', l.remetente) ?? antes[i]?.remetente ?? {}, destinatario: parte('Destinatário', l.destinatario) ?? antes[i]?.destinatario ?? {},
      campos: {
        ...Object.fromEntries([...Object.keys(NA_PRIMEIRA), ...NUMEROS, 'cte_transportadora'].map((c) => [c, texto(l, c)])),
        chaves: lista(texto(l, 'nfes')).replaceAll(',', '\n'), ...doAjuste(l, i + 1),
      },
    })),
  };
}

/** Onde a tela marca o erro que o servidor apontou em `entregas.N.campo`. */
export function ondeMarcar(campo: string, outras: Entrega[]) {
  const [, n, resto] = /^entregas\.(\d+)\.(.+)$/.exec(campo) ?? [];
  if (!n) return naCidade(campo);
  const aqui = naCidade(resto.replace('_cod_mun', '_municipio'));
  const parte = aqui === 'remetente' || aqui === 'destinatario' ? `${aqui}.documento` : aqui;
  const daPrimeira = n === '1' || (outras[Number(n) - 2]?.mesmaColeta && /^(remetente|coleta_|cep_coleta)/.test(aqui));
  return daPrimeira && aqui !== 'valor_frete' ? NA_PRIMEIRA[parte] ?? parte : `entregas.${n}.${parte}`;
}

/** O valor e o peso com mais esta NF-e: a segunda da mesma entrega soma, a mesma lida de novo só confirma. */
export function somada(campos: Record<string, string>, lida: { chave: string; valor_carga?: unknown; peso?: unknown }, chaves: string[]) {
  if (chaves.length > 1 && chaves.includes(lida.chave)) return {}; // já está no total, junto com as outras
  const soma = chaves.length > 0 && !chaves.includes(lida.chave);
  return Object.fromEntries((['valor_carga', 'peso'] as const).filter((c) => Number(lida[c]))
    .map((c) => [c, noCampo(Math.round((Number(lida[c]) + (soma ? emNumero(campos[c]) : 0)) * 1000) / 1000)]));
}

const cheios = (p: object = {}): Record<string, string> => Object.fromEntries(Object.entries(p).filter(([, v]) => v != null && v !== '').map(([k, v]) => [k, String(v)]));
/** Os dados com o que a DANFE traz. Com outra já lida, a pessoa pode ter corrigido: a nova só preenche o que está vazio. */
export const juntar = (atual: object | undefined, lido: object | undefined, temOutra: boolean) => ({ ...atual, ...cheios(lido), ...(temOutra ? cheios(atual) : {}) });

/** A entrega com mais uma DANFE lida. `primeira`: o remetente da primeira entrega. */
export function comDanfe(entrega: Entrega, lida: Partial<Leitura> & { chave: string }, primeira: Parte): Entrega {
  const chaves = (entrega.campos.chaves ?? '').split(/\s+/).filter(Boolean);
  const temOutra = chaves.some((c) => c !== lida.chave);
  const outroVendedor = outro(primeira, lida.remetente);
  return {
    mesmaColeta: lida.remetente?.documento ? !outroVendedor : entrega.mesmaColeta,
    remetente: outroVendedor ? juntar(entrega.remetente, lida.remetente, temOutra) : entrega.remetente,
    destinatario: juntar(entrega.destinatario, lida.destinatario, temOutra),
    campos: {
      ...entrega.campos, ...somada(entrega.campos, lida, chaves),
      chaves: [...new Set([...chaves, lida.chave])].join('\n'),
    },
  };
}

/** No formulário: uma placa por entrega além da primeira, o botão de mais uma e a divisão do frete. */
export function OutrasEntregas({ f, nota, agir }: { f: Formulario; nota?: Nota; agir: Agir }) {
  const { e } = useEstilos();
  return (
    <>
      {f.entregas.map((_, i) => <UmaEntrega key={i} f={f} i={i} nota={nota} agir={agir} />)}
      <Placa titulo={f.entregas.length ? 'Mais uma entrega?' : 'Tem mais de uma entrega?'}>
        <Text style={e.texto}>A mesma viagem pode levar carga para mais de um lugar. Cada entrega tem os dados dela.</Text>
        <Botao e={e} texto="Pôr outra entrega" acao={() => f.setEntregas((todas) => [...todas, NOVA])} secundario />
      </Placa>
      {f.entregas.length ? <DivisaoDoFrete f={f} /> : null}
    </>
  );
}

function UmaEntrega({ f, i, nota, agir }: { f: Formulario; i: number; nota?: Nota; agir: Agir }) {
  const { e, escolha } = useEstilos();
  const n = i + 2;
  const entrega = f.entregas[i];
  const mudar = (campo: string) => (v: string) => f.mudarEntrega(i, (x) => ({ ...x, campos: { ...x.campos, [campo]: v } }), campo);
  const levar = (lida: Partial<Leitura> & { chave: string; conferencia: Conferencia }) => {
    if (lida.foto) f.setFoto(lida.foto);
    f.marcarChave(`entregas.${n}.nfes`, lida.conferencia);
    f.conferirPartes(lida);
    f.mudarEntrega(i, (x) => comDanfe(x, lida, f.remetente));
  };
  const campo = (nome: string, rotulo: string) => (
    <Campo key={nome} e={e} rotulo={`${rotulo} da entrega ${n}`} valor={entrega.campos[nome]} mudar={mudar(nome)} erro={f.erros[`entregas.${n}.${nome}`]} {...(nome === 'cte_transportadora' ? { formato: 'chave' as const } : comoDigita(nome))} />
  );
  // O CEP traz a cidade da ponta dele, se ainda não há nenhuma.
  const mudarCep = (ponta: 'coleta' | 'descarga', parte: Parte) => (v: string) => {
    mudar(`cep_${ponta}`)(v);
    completar('cep', v, ['municipio', 'uf']).then((achou) => {
      const { municipio, uf } = achou?.campos<Parte>({}) ?? {};
      if (!municipio) return;
      f.mudarEntrega(i, (x) => (lugar(x.campos, ponta, parte)[`${ponta}_municipio`] ? x : { ...x, campos: { ...x.campos, [`${ponta}_municipio`]: municipio, [`${ponta}_uf`]: uf ?? '' } }), `${ponta}_municipio`);
    });
  };
  const cidade = (ponta: 'coleta' | 'descarga', rotulo: string, parte: Parte) => {
    const la = lugar(entrega.campos, ponta, parte);
    return (
      <>
        <CampoCidade e={e} rotulo={`${rotulo} ${n}`} valor={la[`${ponta}_municipio`]} uf={la[`${ponta}_uf`]}
          erro={f.erros[`entregas.${n}.${ponta}_municipio`]} mudar={(c, uf) => (mudar(`${ponta}_municipio`)(c), mudar(`${ponta}_uf`)(uf))} />
        <Campo e={e} rotulo={`CEP da ${ponta} da entrega ${n}`} valor={la[`cep_${ponta}`]} mudar={mudarCep(ponta, parte)} erro={f.erros[`entregas.${n}.cep_${ponta}`]} formato="cep" />
      </>
    );
  };
  const trocou = (ponta: 'coleta' | 'descarga') => (antes: Parte, nova: Parte) =>
    f.mudarEntrega(i, (x) => ({ ...x, campos: outraPonta(x.campos, [`${ponta}_municipio`, `${ponta}_uf`, `cep_${ponta}`], antes, nova) }));
  const daParte = (papel: 'remetente' | 'destinatario') => (acao: Parte | ((p: Parte) => Parte)) =>
    f.mudarEntrega(i, (x) => ({ ...x, [papel]: typeof acao === 'function' ? acao(x[papel]) : acao }));
  return (
    <>
      <Placa titulo={`Entrega ${n}`}>
        <LerDanfe nota={nota?.name} de={` da entrega ${n}`} agir={agir} aoLer={levar} />
        <Escolha e={escolha} rotulo={`A carga da entrega ${n} sai do mesmo lugar da primeira?`} opcoes={SIM_NAO} valor={entrega.mesmaColeta ? '1' : '0'}
          mudar={(v) => f.mudarEntrega(i, (x) => ({ ...x, mesmaColeta: v === '1' }))} />
        <Campo e={e} rotulo={`Chaves das NF-e da entrega ${n} (uma por linha)`} valor={entrega.campos.chaves} mudar={(v) => (mudar('chaves')(v), f.corrigido(`entregas.${n}.nfes`))} erro={f.erros[`entregas.${n}.nfes`]} formato="chaves" linhas />
        {entrega.campos.chaves?.trim() ? null : (
          <Campo e={e} rotulo={`Sem NF-e? O que vai na carga da entrega ${n}`} valor={f.campos.declaracao} mudar={(v) => (f.mudar('declaracao')(v), f.corrigido(`entregas.${n}.nfes`))} />
        )}
        {f.subcontratado ? campo('cte_transportadora', 'CT-e da transportadora') : null}
        {CARGA.map(([nome, rotulo]) => campo(nome, rotulo))}
        {cidade('descarga', 'Cidade da entrega', entrega.destinatario)}
        {entrega.mesmaColeta ? null : cidade('coleta', 'Cidade onde carrega a entrega', entrega.remetente)}
        <Botao e={e} texto={`Tirar a entrega ${n}`} acao={() => f.setEntregas((todas) => todas.filter((_, j) => j !== i))} secundario />
      </Placa>
      {entrega.mesmaColeta ? null : <CamposDaParte f={f} titulo={`Remetente da entrega ${n}`} parte={`entregas.${n}.remetente`} valor={entrega.remetente} setValor={daParte('remetente')} aoTrocar={trocou('coleta')} />}
      <CamposDaParte f={f} titulo={`Destinatário da entrega ${n}`} parte={`entregas.${n}.destinatario`} valor={entrega.destinatario} setValor={daParte('destinatario')} aoTrocar={trocou('descarga')} />
    </>
  );
}

function DivisaoDoFrete({ f }: { f: Formulario }) {
  const { e } = useEstilos();
  const ajustes = [f.ajuste, ...f.entregas.map((x) => x.campos)];
  const mudar = (i: number, campo: string) => (v: string) =>
    i ? f.mudarEntrega(i - 1, (x) => ({ ...x, campos: { ...x.campos, [campo]: v } }), campo) : (f.corrigido(`entregas.1.${campo}`), f.setAjuste((a) => ({ ...a, [campo]: v })));
  return (
    <Placa titulo="Divisão do frete">
      <Text style={e.texto}>O frete é o total da viagem. O app divide entre as entregas pelo peso de cada uma.</Text>
      <Text style={e.apoio}>Para dividir também pela distância, ponha os km de todas. Em Distância da viagem, vão os km até a primeira entrega.</Text>
      <Recolhido titulo="Quero outra divisão" aberto={ajustes.some((a) => a.ajuste_motivo || a.valor_frete)}>
        {ajustes.map((a, i) => [
          <Campo key={`v${i}`} e={e} rotulo={`Frete da entrega ${i + 1}`} valor={a.valor_frete} mudar={mudar(i, 'valor_frete')} erro={f.erros[`entregas.${i + 1}.valor_frete`]} formato="dinheiro" />,
          <Campo key={`m${i}`} e={e} rotulo={`Por que mudar o frete da entrega ${i + 1}`} valor={a.ajuste_motivo} mudar={mudar(i, 'ajuste_motivo')} />,
        ])}
      </Recolhido>
    </Placa>
  );
}

/** Quem recebe e onde: duas entregas podem ser na mesma cidade. */
export function paraOnde(nota: Nota, linha: Record<string, unknown>) {
  const nome = nota.participantes.find((p) => p.papel === 'Destinatário' && p.documento === linha.destinatario)?.nome;
  return [nome, linha.descarga_municipio && `${linha.descarga_municipio}${linha.descarga_uf ? ` (${linha.descarga_uf})` : ''}`].filter(Boolean).join(', ') || 'A definir';
}

/** No Conferir: para onde vai cada carga e quanto do frete é dela. */
export function EntregasDaNota({ nota }: { nota?: Nota }) {
  const linhas = (nota?.entregas ?? []) as Record<string, string | number>[];
  if (linhas.length < 2) return null;
  return (
    <PlacaDaTela titulo={`${linhas.length} entregas`}>
      <Dados linhas={linhas.map((l, i) => [`${i + 1}. ${paraOnde(nota!, l)}`, real(Number(l.valor_frete) || 0)])} />
      <Texto apoio>É a parte do frete de cada entrega. Para mudar, toque no lápis e abra Divisão do frete.</Texto>
    </PlacaDaTela>
  );
}

/** Um CT-e por entrega ou um só. O app confere as condições da norma; o imposto próprio de uma carga ele não vê, e pergunta. */
export function UmCteSo({ nota, escolher }: { nota?: Nota; escolher: (simplificado: boolean) => void }) {
  const [perguntando, setPerguntando] = useState(false);
  const opcao = nota?.cte_simplificado;
  if (!nota || !opcao) return null;
  if (Number(nota.simplificado)) {
    return (
      <>
        <Aviso tom="info" titulo="Um CT-e só" texto="Você escolheu o CT-e Simplificado: todas as entregas vão num documento." />
        <Botao e={botoes} texto="Voltar para um CT-e por entrega" acao={() => escolher(false)} secundario />
      </>
    );
  }
  if (!opcao.pode) {
    return (
      <Recolhido titulo="Por que não sai um CT-e só?">
        <Texto>Para juntar tudo no CT-e Simplificado, a norma pede:</Texto>
        <Lista>{opcao.motivos.map((m) => <Texto key={m}>{`${m[0].toUpperCase()}${m.slice(1)}.`}</Texto>)}</Lista>
      </Recolhido>
    );
  }
  if (!perguntando) {
    return (
      <>
        <Aviso tom="info" titulo="Dá para sair um CT-e só" texto="Quem paga é o mesmo e as entregas terminam no mesmo estado. No CT-e Simplificado, todas vão num documento." />
        {nota.travados?.includes('entregas') ? <Aviso tom="aviso" titulo="Sem a Estadia da entrega" texto="No CT-e Simplificado não dá para emitir depois a hora parada na entrega nem o aumento do frete. Se isso puder acontecer, deixe um CT-e por entrega." /> : null}
        <Botao e={botoes} texto="Usar um CT-e só" acao={() => setPerguntando(true)} secundario />
      </>
    );
  }
  return (
    <>
      <Aviso tom="aviso" titulo="Alguma carga tem isenção ou desconto de ICMS só dela?" texto="O app não consegue ver isso. O CT-e Simplificado só vale com o mesmo imposto em todas as entregas. Na dúvida, pergunte ao seu contador." />
      <Botao e={botoes} texto="Nenhuma tem: usar um CT-e só" acao={() => (setPerguntando(false), escolher(true))} secundario />
      <Botao e={botoes} texto="Tem, ou não sei" acao={() => setPerguntando(false)} secundario />
    </>
  );
}
