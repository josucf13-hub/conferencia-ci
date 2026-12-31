// As entregas da Nota que veio de um Frete com várias coletas ou entregas (#115): em cada uma a pessoa diz quem manda, quem recebe,
// as NF-e e o valor da carga. A rota e a parte do frete são as do Frete fechado, e a que já tem CT-e não muda mais.
import type { SetStateAction } from 'react';
import { Text } from 'react-native';

import { Botao, Campo, Resumo } from '../componentes';
import { emNumero, noCampo } from '../dinheiro';
import { real } from '../frete';
import { limpar } from './campos';
import { CamposDaParte, Placa, useEstilos, type Nota, type Parte } from './comum';
import type { Formulario } from './formulario';

export type EntregaDoFrete = { linha: Record<string, unknown>; remetente: Parte; destinatario: Parte; chaves: string; valor_carga: string; peso: string; saiu: boolean };

const texto = (v: unknown) => (v == null ? '' : String(v));
const local = (x: Record<string, unknown>, ponta: 'coleta' | 'descarga'): Parte => ({
  municipio: texto(x[`${ponta}_municipio`]), cod_mun: texto(x[`${ponta}_cod_mun`]), uf: texto(x[`${ponta}_uf`]), cep: texto(x[`cep_${ponta}`]),
});

/** As entregas que esta tela edita: só as que vieram do Frete. `atuais` guarda o que ainda não tem CPF ou CNPJ. */
export function lerEntregas(nota: Nota, atuais: EntregaDoFrete[]): EntregaDoFrete[] {
  if (!nota.travados?.includes('entregas')) return [];
  // O produtor com duas fazendas tem o mesmo CPF e uma inscrição estadual em cada uma: a linha diz qual.
  const parte = (papel: string, documento: unknown, ie: unknown) => {
    const iguais = documento ? nota.participantes.filter((p) => p.papel === papel && p.documento === documento) : [];
    return iguais.find((p) => ie && p.ie === ie) ?? iguais[0];
  };
  return (nota.entregas ?? []).map((linha, i) => ({
    linha,
    remetente: parte('Remetente', linha.remetente, linha.remetente_ie) ?? atuais[i]?.remetente ?? local(linha, 'coleta'),
    destinatario: parte('Destinatário', linha.destinatario, linha.destinatario_ie) ?? atuais[i]?.destinatario ?? local(linha, 'descarga'),
    chaves: texto(linha.nfes).split(',').join('\n'),
    valor_carga: noCampo(linha.valor_carga || ''),
    peso: noCampo(linha.peso || ''),
    // O CT-e Simplificado não tem número de entrega: é de todas.
    saiu: nota.documentos.some((d) => d.tipo === 'CT-e' && (d.grupo || String(i + 1)) === String(i + 1) && ['Enviado', 'Autorizado', 'Cancelado', 'Encerrado'].includes(d.situacao)),
  }));
}

export const entregasDoCorpo = (entregas: EntregaDoFrete[]) =>
  entregas.map((x) => ({
    ...x.linha, remetente: x.remetente.documento ?? '', remetente_ie: x.remetente.ie ?? '', destinatario: x.destinatario.documento ?? '', destinatario_ie: x.destinatario.ie ?? '', nfes: x.chaves.split(/\s+/).filter(Boolean).join(','),
    valor_carga: emNumero(x.valor_carga), peso: emNumero(x.peso),
  }));

/** Quem manda e quem recebe, uma vez cada; com outra inscrição estadual, é outro lugar. */
export function partesDasEntregas(entregas: EntregaDoFrete[]) {
  const todas = entregas.flatMap((x) => [{ ...limpar(x.remetente), papel: 'Remetente' }, { ...limpar(x.destinatario), papel: 'Destinatário' }] as (Parte & { papel: string })[]);
  return todas.filter((p, i) => todas.findIndex((q) => q.papel === p.papel && q.documento === p.documento && q.ie === p.ie) === i);
}

export function EntregasDoFrete({ f }: { f: Formulario }) {
  const { e } = useEstilos();
  // Funcional: o endereço achado pelo CNPJ ou pelo CEP chega depois, e não desfaz o que a pessoa digitou enquanto isso.
  const mudarParte = (i: number, qual: 'remetente' | 'destinatario') => (v: SetStateAction<Parte>) =>
    f.setDoFrete((atuais) => atuais.map((x, n) => (n === i ? { ...x, [qual]: typeof v === 'function' ? v(x[qual]) : v } : x)));
  const mudar = (i: number, novo: Partial<EntregaDoFrete>) => f.setDoFrete((atuais) => atuais.map((x, n) => (n === i ? { ...x, ...novo } : x)));
  return f.doFrete.map((x, i) => {
    const n = i + 1;
    return (
      <Placa key={n} titulo={`Entrega ${n}: ${x.linha.coleta_municipio}/${x.linha.coleta_uf} para ${x.linha.descarga_municipio}/${x.linha.descarga_uf}`}>
        <Resumo e={e} rotulo="Parte do frete" valor={real(Number(x.linha.valor_frete))} />
        {x.linha.ajuste_motivo ? <Resumo e={e} rotulo="Motivo do ajuste" valor={String(x.linha.ajuste_motivo)} /> : null}
        {x.saiu ? (
          <Text style={e.texto}>{`O CT-e desta entrega já saiu: de ${x.remetente.nome ?? ''} para ${x.destinatario.nome ?? ''}.`}</Text>
        ) : (
          <>
            {i > 0 && <Botao e={e} secundario texto={`Entrega ${n}: mesmo remetente da entrega 1`} acao={() => mudar(i, { remetente: f.doFrete[0].remetente })} />}
            <CamposDaParte f={f} titulo={`Remetente da entrega ${n}`} parte={i ? `entregas.${n}.remetente` : 'remetente'} valor={x.remetente} setValor={mudarParte(i, 'remetente')} />
            {i > 0 && <Botao e={e} secundario texto={`Entrega ${n}: mesmo destinatário da entrega 1`} acao={() => mudar(i, { destinatario: f.doFrete[0].destinatario })} />}
            <CamposDaParte f={f} titulo={`Destinatário da entrega ${n}`} parte={i ? `entregas.${n}.destinatario` : 'destinatario'} valor={x.destinatario} setValor={mudarParte(i, 'destinatario')} />
            {/* shortcut: a leitura da DANFE e do código de barras preenche só a Nota de uma entrega; aqui a chave se digita ou cola. */}
            <Campo e={e} rotulo={`Chaves das NF-e da entrega ${n} (uma por linha)`} formato="chaves" valor={x.chaves} mudar={(chaves) => mudar(i, { chaves })} linhas />
            <Campo e={e} rotulo={`Valor da carga da entrega ${n} (R$)`} formato="dinheiro" valor={x.valor_carga} mudar={(valor_carga) => mudar(i, { valor_carga })} />
            <Campo e={e} rotulo={`Peso da entrega ${n} (kg)`} formato="numero" valor={x.peso} mudar={(peso) => mudar(i, { peso })} />
          </>
        )}
      </Placa>
    );
  });
}
