// Conferir: "Está tudo certo?" com o que foi salvo e o lápis que volta ao formulário, e "O que vai sair" com os
// avisos, as pendências e o Emitir; na Nota preparada, o link para o TAC em vez do Emitir (#88).
import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { naFila } from '../api';
import { Botao, Resumo } from '../componentes';
import { emNumero } from '../dinheiro';
import { Icone } from '../icone';
import { Aviso, botoes, Coluna, Dados, Duas, e as p, LinkTexto, Lista, Placa, real, Recolhido, Texto, useLargo } from '../pecas';
import { alvo, cor, raio } from '../tema';
import { estado as nomeDoEstado, noEstado } from '../ufs';
import { aPrazo, lerParcelas } from './campos';
import { CiotDepois } from './ciot';
import type { Antt, Nota } from './comum';
import { Cartoes } from './documentos';
import { EntregasDaNota, paraOnde, UmCteSo } from './entregas';
import { PerguntaDaAverbacao } from './emissao';
import type { Formulario } from './formulario';
import * as br from '../formatos';

/** A Nota só da Estadia (#106): os dados são os do documento do frete, e só falta o toque em Emitir. */
export function ConferirEstadia({ nota, emitir }: { nota: Nota; emitir: () => void }) {
  return (
    <Placa titulo={nota.valor_estadia ? 'Conferir a Estadia' : 'Conferir o complemento do frete'}>
      <Resumo e={p} rotulo="Documento" valor={nota.cte_complementado ? 'CT-e complementar, ligado ao CT-e do frete' : nota.valor_estadia ? 'NFS-e só da Estadia' : 'NFS-e só do complemento'} />
      <Resumo e={p} rotulo={nota.valor_estadia ? 'Estadia' : 'Complemento do frete'} valor={real(Number(nota.valor_estadia || nota.valor_frete))} />
      <Resumo e={p} rotulo="De" valor={`${nota.origem_municipio ?? ''} (${nota.origem_uf ?? ''})`} />
      <Resumo e={p} rotulo="Para" valor={`${nota.destino_municipio ?? ''} (${nota.destino_uf ?? ''})`} />
      {nota.cte_complementado ? <Resumo e={p} rotulo="Chave do CT-e do frete" valor={br.chave(nota.cte_complementado)} /> : null}
      <Texto>O documento do frete não muda.</Texto>
      <Tributos nota={nota} />
      {nota.pendencias.length ? <OQueFalta pendencias={nota.pendencias} /> : <Botao e={botoes} icone="send" texto="Emitir" acao={emitir} />}
    </Placa>
  );
}

const juntar = (...partes: (string | null | undefined)[]) => partes.filter(Boolean).join(', ');

const cidade = (nome?: string, municipio?: string, uf?: string) => juntar(nome, municipio && `${municipio}${uf ? ` (${uf})` : ''}`);

function Linha({ rotulo, valor, corrigir }: { rotulo: string; valor: string; corrigir: () => void }) {
  return (
    <View style={estilos.linha}>
      <View style={p.encolhe}>
        <Text style={p.apoio}>{rotulo}</Text>
        <Text style={p.forte}>{valor}</Text>
      </View>
      {/* O lápis volta ao formulário, com os dados como estão. */}
      <Pressable role="button" aria-label={`Corrigir ${rotulo}`} onPress={corrigir} style={estilos.lapis}>
        <Icone nome="pencil" tamanho={24} cor={cor.tinta} />
      </Pressable>
    </View>
  );
}

// Com várias entregas, o formulário tem os dados da primeira; o Conferir mostra os da viagem, que o servidor soma.
const entregasDe = (nota?: Nota) => ((nota?.entregas?.length ?? 0) > 1 ? nota!.entregas! : []);
const valorDe = ({ campos }: Pick<Formulario, 'campos'>, nota?: Nota) => (entregasDe(nota).length ? Number(nota!.valor_carga) || 0 : emNumero(campos.valor_carga));
const pesoDe = ({ campos }: Pick<Formulario, 'campos'>, nota?: Nota) => (entregasDe(nota).length ? Number(nota!.peso) || 0 : emNumero(campos.peso));

// O que o cadastro público diz diferente da DANFE, de cada empresa da viagem.
const avisosDasPartes = (f: Formulario) => [...new Set([f.remetente, f.destinatario, ...f.entregas.flatMap((x) => [x.remetente, x.destinatario])].flatMap(f.avisosDe))];

/** O que o Ouvir lê no Conferir: a Nota inteira em frases curtas, e o que falta. */
export function falaDoConferir(f: Formulario, nota?: Nota) {
  const { campos, remetente, destinatario } = f;
  const ponta = (nome?: string, municipio?: string) => [nome, municipio].filter(Boolean).join(', ') || 'a definir';
  const frete = emNumero(campos.valor_frete);
  const varias = entregasDe(nota);
  const peso = pesoDe({ campos }, nota);
  const para = varias.length ? `${varias.length} entregas: ${varias.map((x) => paraOnde(nota!, x)).join('; ')}` : ponta(destinatario.nome, campos.destino_municipio);
  return [
    'Confira a sua Nota.',
    // Na Nota de um Frete com mais de uma entrega (#117), cada uma tem quem manda e quem recebe; aqui vão só as cidades.
    nota?.travados?.includes('entregas') && varias.length ? `De ${ponta(undefined, campos.origem_municipio)} para ${ponta(undefined, campos.destino_municipio)}, com ${varias.length} entregas.`
      : `De ${ponta(remetente.nome, campos.origem_municipio)}. Para ${para}.`,
    campos.produto && `Carga: ${campos.produto}${peso ? `, ${br.numero(peso)} quilos` : ''}.`,
    valorDe(f, nota) > 0 && `Valor da carga: ${real(valorDe(f, nota))}.`,
    `Frete: ${frete ? real(frete) : 'falta'}.`,
    nota?.descontos && `Cai na sua conta: ${real(nota.descontos.recebe)}. ${nota.descontos.textos.join(' ')}`,
    ...(nota?.icms_avisos ?? []).map((a) => `ICMS do frete que começa ${noEstado(a.uf)}. ${a.texto}`),
    ...avisosDasPartes(f),
    ...(nota?.ie_avisos ?? []).map((a) => a.texto),
    nota?.pendencias.length ? `Falta: ${nota.pendencias.join(' ')}` : nota?.so_na_nff ? 'Se está tudo certo, copie os dados e emita na Nota Fiscal Fácil.' : 'Se está tudo certo, toque em Emitir.',
  ].filter(Boolean).join(' ');
}

/** A ANTT, perguntada de novo quando o Conferir abre (rota/emissor/antt.py). Só avisa: sem resposta, a Nota segue. */
export function useAntt(nota: Pick<Nota, 'name' | 'antt'> | undefined, aberta: boolean) {
  const [chegou, setChegou] = useState<{ de: unknown; antt?: Antt | null }>();
  const de = nota?.antt; // salvou a Nota de novo: o quadro é outro, e a resposta anterior pode ser de outro número
  useEffect(() => {
    if (aberta && de) naFila('rota.emissor.antt.conferir_nota', { nota: nota!.name }).then((antt) => setChegou({ de, antt }), () => undefined);
  }, [aberta, de]);
  return (chegou && chegou.de === de ? chegou.antt : de) ?? undefined;
}

const DA_ANTT = { rntrc: 'RNTRC', ciot: 'CIOT' } as const;
export function AvisosDaAntt({ antt }: { antt?: Antt }) {
  if (!antt) return null;
  const problemas = antt.itens.filter((i) => i.situacao === 'Problema');
  const certos = antt.itens.filter((i) => i.situacao === 'Confirmado').map((i) => DA_ANTT[i.campo]);
  const sem = antt.itens.filter((i) => i.situacao === 'Ainda não conferido');
  // Ela pode ter respondido outra coisa: diz o que foi, uma vez só.
  const motivos = [...new Set(sem.map((i) => i.texto || 'A ANTT ainda não respondeu.'))].filter((t) => !problemas.some((p) => p.texto === t));
  return (
    <>
      {problemas.map((i) => <Aviso key={i.campo} titulo={`Confira o ${DA_ANTT[i.campo]}`} texto={`${i.texto} ${antt.multa ?? ''}`.trim()} />)}
      {certos.length ? <Aviso tom="ok" texto={`${certos.join(' e ')}: a ANTT confirmou.`} /> : null}
      {sem.length ? <Aviso tom="info" titulo={`${sem.map((i) => DA_ANTT[i.campo]).join(' e ')}: ainda não conferido`} texto={[...motivos, 'Você pode emitir.'].join(' ')} /> : null}
    </>
  );
}

/** O Emitir de quem a ANTT avisou: corrigir vem na frente, e emitir assim mesmo pede um segundo toque. */
export function EmitirComAviso({ antt, corrigir, emitir, ocupado }: { antt?: Antt; corrigir: (campo: 'rntrc' | 'ciot') => void; emitir: () => void; ocupado?: boolean }) {
  const [certeza, setCerteza] = useState(false);
  const problema = antt?.itens.find((i) => i.situacao === 'Problema');
  if (!problema || ocupado) return <Botao e={botoes} icone="send" texto="Emitir" acao={emitir} ocupado={ocupado} />;
  return (
    <>
      <Botao e={botoes} icone="pencil" texto={`Corrigir o ${DA_ANTT[problema.campo]}`} acao={() => corrigir(problema.campo)} />
      {certeza ? <Texto>A ANTT avisou que algo não bate. Emitir mesmo com o risco de multa?</Texto> : null}
      <Botao e={botoes} secundario texto={certeza ? 'Sim, emitir com o aviso' : 'Emitir assim mesmo'} acao={() => (certeza ? emitir() : setCerteza(true))} />
    </>
  );
}

/** O Emitir com o motivo quando ainda não dá. No celular fica na barra parada embaixo, com o trecho e o valor. */
export function BarraDeEmitir({ f, nota, antt, emitir, corrigir, corrigirRntrc, naBarra }: { f: Formulario; nota?: Nota; antt?: Antt; emitir: (averbacaoValeParaTodos?: boolean) => void; corrigir: (campo?: string) => void; corrigirRntrc: () => void; naBarra?: boolean }) {
  const [perguntando, setPerguntando] = useState(false);
  const duvida = nota?.averbacao_em_duvida;
  const falta = nota?.pendencias.length ?? 0;
  const { origem_municipio: de, destino_municipio, valor_frete: valor } = f.campos;
  const varias = entregasDe(nota).length;
  const para = varias ? `${varias} entregas` : destino_municipio;
  return (
    <>
      {naBarra ? (
        <View style={p.entre}>
          <Text style={[p.apoio, p.encolhe]}>{de && para ? `${de}${varias ? ', ' : ' para '}${para}` : ''}</Text>
          {emNumero(valor) ? <Text style={[p.forte, p.numero]}>{real(emNumero(valor))}</Text> : null}
        </View>
      ) : null}
      {perguntando && duvida
        ? <PerguntaDaAverbacao {...duvida} vale={() => (setPerguntando(false), emitir(true))} outro={() => (setPerguntando(false), corrigir())} />
        : <EmitirComAviso antt={antt} corrigir={(campo) => (campo === 'rntrc' ? corrigirRntrc() : corrigir('CIOT'))} emitir={() => (duvida ? setPerguntando(true) : emitir())} ocupado={falta > 0} />}
      {falta ? <Texto apoio>{falta === 1 ? 'Falta 1 dado para emitir.' : `Faltam ${falta} dados para emitir.`}</Texto> : null}
    </>
  );
}

export function Tributos({ nota }: { nota?: Nota }) {
  return nota?.tributos?.map((t) => (
    <Texto key={t.grupo ?? 'unico'} apoio>
      {`Tributos previstos${t.grupo ? ` (entrega ${t.grupo})` : ''}: CFOP ${t.cfop}${t.icms ? `, ICMS ${real(t.icms)}` : ''}${t.ibs ? `, IBS ${real(t.ibs)}` : ''}${t.cbs ? `, CBS ${real(t.cbs)}` : ''}.`}
    </Texto>
  ));
}

export function OQueFalta({ pendencias }: { pendencias: string[] }) {
  return (
    <>
      <View style={estilos.falta}>
        <Icone nome="circle-dashed" cor={cor.aviso} />
        <Text role="heading" aria-level={2} style={[p.tituloPlaca, { color: cor.aviso }]}>Antes de emitir, falta:</Text>
      </View>
      <View role="list" style={{ gap: 8 }}>
        {pendencias.map((texto) => (
          <Text key={texto} role="listitem" style={p.texto}>{`• ${texto}`}</Text>
        ))}
      </View>
    </>
  );
}

// O campo do formulário que o lápis de cada linha abre; sem ele aqui, o formulário abre no topo.
const CAMPO_DA_LINHA: Record<string, string | undefined> = {
  De: 'Cidade de origem', Para: 'Cidade de destino', 'O que vai': 'Produto', 'Peso, em kg': 'Peso (kg)', 'Valor da carga': 'Valor da carga (R$)',
  'Valor do frete': 'Valor do frete que você recebe (R$)', 'Quem paga o frete': 'Quem paga o frete', CIOT: 'CIOT', 'Apólice e averbação': 'Número da apólice',
  'Caminhão': 'Qual caminhão da frota faz a viagem', Motorista: 'Qual motorista da frota dirige',
};

export function Conferir(props: { f: Formulario; nota?: Nota; antt?: Antt; corrigirRntrc: () => void; paraTac: boolean; emitir: (averbacaoValeParaTodos?: boolean) => void; corrigir: (campo?: string) => void; preencher?: () => void; completarCadastro?: () => void; corrigirEmitente: () => void; umCteSo: (sim: boolean) => void }) {
  const { f, nota, paraTac, corrigir, preencher } = props;
  const { campos, remetente, destinatario, tomador } = f;
  const largo = useLargo();
  const varias = entregasDe(nota);
  const frete = emNumero(campos.valor_frete) ? real(emNumero(campos.valor_frete)) : '';
  const ufs = [...new Set([campos.origem_uf, ...(varias.length ? varias.map((x) => String(x.descarga_uf ?? '')) : [campos.destino_uf])].filter(Boolean))].map(nomeDoEstado).join(' e ');
  const comValor = (linhas: [string, string | undefined | false][]) => linhas.filter((l): l is [string, string] => Boolean(l[1]));
  // Só as linhas com valor: sem dado não aparece como vazio nem como zero.
  // Nenhum cadastro público confere estes quatro: só a pessoa, com a folha na mão.
  const soVoce = comValor([
    ['Para', f.doFrete.length ? cidade(undefined, campos.destino_municipio, campos.destino_uf) : varias.length ? `${varias.length} entregas` : cidade(destinatario.nome, campos.destino_municipio, campos.destino_uf)],
    ['O que vai', campos.produto],
    ['Peso, em kg', pesoDe(f, nota) ? br.numero(pesoDe(f, nota)) : ''],
    ['Valor da carga', valorDe(f, nota) ? real(valorDe(f, nota)) : ''],
  ]);
  const daFrota = Boolean(nota?.empresa) && !paraTac; // a Empresa escolheu o caminhão e quem dirige: os dois à vista
  const principais = comValor([
    ['Caminhão', daFrota && br.placa(nota?.placa)],
    ['Motorista', daFrota && br.nomeDePessoa(nota?.condutor_nome ?? '')],
    ['De', cidade(f.doFrete.length ? undefined : remetente.nome, campos.origem_municipio, campos.origem_uf)],
    ...f.doFrete.map((x, i): [string, string] => [`Entrega ${i + 1}`, `${x.remetente.nome ?? ''} para ${x.destinatario.nome ?? ''}, ${br.peso(emNumero(x.peso))}, ${real(Number(x.linha.valor_frete))} do frete`]),
    ['Valor do frete', frete],
  ]);
  const outros = comValor([
    ['Quem paga (transportadora)', f.subcontratado && tomador.nome],
    ['Você faz', f.soUmTrecho && 'Só um trecho da viagem'],
    ['Pega a carga com', f.soUmTrecho && f.expedidor?.nome],
    ['Entrega a carga para', f.soUmTrecho && f.recebedor?.nome],
    ['Estados no caminho', campos.percurso],
    ['Quem paga o frete', campos.pagamento_nome],
    ['CIOT', campos.ciot],
    ['Pagamento', campos.pagamento_a_prazo === '1' && !nota?.contratantes?.length && aPrazo(campos.pagamento_adiantamento, lerParcelas(f.parcelas))],
    ['Apólice e averbação', juntar(campos.apolice, campos.averbacao)],
  ]);
  const descontos = nota?.descontos;
  const falta = nota?.pendencias.length ?? 0;
  const estado = falta ? 'Falta' : 'A emitir';
  // Origem e destino na mesma cidade: sai a NFS-e, sem CT-e nem MDF-e (#66).
  const igual = (a?: string, b?: string) => Boolean(a && b && a.trim().toLowerCase() === b.trim().toLowerCase());
  const naCidade = !varias.length && igual(campos.origem_municipio, campos.destino_municipio) && igual(campos.origem_uf, campos.destino_uf);
  const outroFaz = f.subcontratado && campos.mdfe_transportadora === 'Sim';

  return (
    <Duas>
      <Coluna>
        {falta ? (
          <Placa>
            <OQueFalta pendencias={nota!.pendencias} />
            {preencher ? <Botao e={botoes} icone="pencil" texto="Preencher o que falta" acao={preencher} /> : null}
            {props.completarCadastro ? <Botao e={botoes} secundario={Boolean(preencher)} texto="Completar o cadastro" acao={props.completarCadastro} /> : null}
          </Placa>
        ) : null}
        {/* O que pede atenção vem antes dos dados: embaixo, quem toca em Emitir na barra não chega a ver. */}
        {nota?.icms_avisos?.map((a) => (
          <Aviso key={a.uf} tom="aviso" titulo={`ICMS do frete que começa ${noEstado(a.uf)}`} texto={a.texto} />
        ))}
        {avisosDasPartes(f).map((a) => <Aviso key={a} tom="aviso" texto={a} />)}
        {nota?.ie_avisos?.map(({ texto, de }) => (
          <Aviso key={texto} tom="aviso" texto={texto}>
            {de === 'emitente' ? (paraTac ? null : <Botao e={botoes} secundario texto="Corrigir no seu cadastro" acao={props.corrigirEmitente} />)
              : de ? <Botao e={botoes} secundario texto={`Corrigir a inscrição do ${de}`} acao={() => corrigir(`Inscrição estadual ${de === 'tomador' ? 'da transportadora' : `do ${de}`}`)} />
              : null}
          </Aviso>
        ))}
        {nota?.ciot_aviso ? <CiotDepois aviso={nota.ciot_aviso} /> : null}
        <AvisosDaAntt antt={props.antt} />
        {nota?.rntrc_aviso ? <Aviso tom="aviso" texto={nota.rntrc_aviso} /> : null}
        <Placa titulo="Está tudo certo?">
          <Texto>Algo errado? Toque no lápis.</Texto>
          {soVoce.length ? (
            <View style={estilos.soVoce}>
              <Text style={p.forte}>{f.chaves.trim() ? 'Compare com a DANFE. Só você consegue conferir isto:' : 'Só você consegue conferir isto:'}</Text>
              <Lista>
                {soVoce.map(([rotulo, valor]) => <Linha key={rotulo} rotulo={rotulo} valor={valor} corrigir={() => corrigir(CAMPO_DA_LINHA[rotulo])} />)}
              </Lista>
            </View>
          ) : null}
          <Lista>
            {principais.map(([rotulo, valor]) => <Linha key={rotulo} rotulo={rotulo} valor={valor} corrigir={() => corrigir(CAMPO_DA_LINHA[rotulo])} />)}
          </Lista>
        </Placa>
        {f.doFrete.length ? null : <EntregasDaNota nota={nota} />}
        {outros.length ? (
          <Placa>
            <Recolhido titulo={outros.length === 1 ? 'Ver o outro dado' : `Ver os outros ${outros.length} dados`}>
              <Lista>
                {outros.map(([rotulo, valor]) => <Linha key={rotulo} rotulo={rotulo} valor={valor} corrigir={() => corrigir(CAMPO_DA_LINHA[rotulo])} />)}
              </Lista>
            </Recolhido>
          </Placa>
        ) : null}
      </Coluna>
      <Coluna estreita>
        <Placa titulo="O que vai sair">
          <Cartoes docs={naCidade ? [['NFS-e', estado]] : [['CT-e', estado], ['MDF-e', outroFaz ? 'Da transportadora' : estado]]} />
          <Dados linhas={comValor([['Valor do frete', frete], ['Estados da viagem', ufs]])} />
          {/* O que foi combinado no Frete não muda aqui, por isso sem o lápis (#106 e #117). */}
          {nota?.valor_estadia ? <Resumo e={p} rotulo="Estadia da coleta" valor={`${real(nota.valor_estadia)}, além do frete`} /> : null}
          {nota?.contratantes?.map((c) => (
            <Resumo key={c.documento} e={p} rotulo={`Paga ${c.nome}`} valor={`${real(c.valor)} por ${c.forma}, ${c.vencimento ? `com ${real(c.adiantamento)} de adiantamento e o resto em ${c.prazo} dias úteis` : 'à vista'}`} />
          ))}
          {nota?.previstos ? <Texto>{nota.previstos}</Texto> : null}
          {paraTac ? null : <UmCteSo nota={nota} escolher={props.umCteSo} />}
          <Tributos nota={nota} />
          {paraTac || nota?.so_na_nff ? null : <Texto apoio>Ao tocar em Emitir, este aparelho assina a Nota.</Texto>}
          {paraTac || !largo || nota?.so_na_nff ? null : <BarraDeEmitir f={f} nota={nota} antt={props.antt} emitir={props.emitir} corrigir={corrigir} corrigirRntrc={props.corrigirRntrc} />}
          {paraTac && nota ? (
            <LinkTexto href={{ pathname: '/preparada', params: { nome: nota.name } }} texto="Mandar o link ao TAC" />
          ) : null}
        </Placa>
        {descontos && !paraTac ? (
          <Placa titulo="Quanto cai na conta">
            <Dados linhas={[
              ['Frete', real(descontos.valor)],
              ...(descontos.por_conta ? [] : descontos.linhas.map(([rotulo, v]): [string, string] => [rotulo, v ? `menos ${real(v)}` : real(0)])),
              ['Cai na sua conta', real(descontos.recebe)],
            ]} />
            {descontos.por_conta ? (
              <>
                <Texto>Depois, você recolhe:</Texto>
                <Dados linhas={descontos.linhas.map(([rotulo, v]) => [rotulo, real(v)])} />
              </>
            ) : null}
            {descontos.textos.map((texto) => <Texto key={texto} apoio>{texto}</Texto>)}
          </Placa>
        ) : null}
      </Coluna>
    </Duas>
  );
}

const estilos = StyleSheet.create({
  falta: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  // A margem negativa deixa o texto e o lápis desta caixa na mesma linha dos de baixo. Âmbar fica para aviso de verdade.
  soVoce: { gap: 8, padding: 14, marginHorizontal: -14, borderRadius: raio.campo, backgroundColor: cor.placa2 },
  linha: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  // O alvo de 48 px passa da linha do texto só para a direita, como o bt-icone do protótipo.
  lapis: { width: alvo.minimo, height: alvo.minimo, marginRight: -12, alignItems: 'center', justifyContent: 'center', borderRadius: alvo.minimo / 2 },
});
