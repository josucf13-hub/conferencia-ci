// Uma viagem de quem dirige pela frota: por onde vai, os PDFs para a fiscalização e o Descarreguei (rota/emissor/viagens.py).
import { useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { View } from 'react-native';

import { chamar } from '../api';
import { assinatura } from '../aparelho';
import { compartilhar } from '../compartilhar';
import { Chegou, Osso, OssoDados, OssoPlaca, OssoSelo, OssoTrajeto, TelaCarregando } from '../carregando';
import { Botao } from '../componentes';
import * as br from '../formatos';
import { guardarViagem, pdfsDaViagem, urlDaViagem } from '../guardadas';
import { porque } from '../mensagem';
import { PDF } from '../nota/comum';
import { lerProntidao, useSoDirige } from '../para-emitir';
import { Aviso, botoes, Dados, Placa, Segurar, SeloDaNota, Tela, Texto, Titulo, Trajeto, Voltar } from '../pecas';
import { useVez } from '../sinal';
import { pontas, type Viagem } from './viagens';

type Lugar = { nome?: string; logradouro?: string; numero?: string; complemento?: string; bairro?: string; municipio: string; uf: string };
type Documento = { tipo: string; situacao: string; numero: number; chave: string; para: string | null };
type Inteira = Viagem & {
  produto?: string; peso?: number; placas: string[]; documentos: Documento[]; falta_coletar: string | null; aviso: string | null; encerrando: boolean; mdfe_da_transportadora: boolean;
  entregas: { coleta: Lugar; entrega: Lugar; peso?: number }[];
};
const onde = (l: Lugar) =>
  [[l.logradouro, l.numero].filter(Boolean).join(', '), l.complemento, l.bairro, `${l.municipio} (${l.uf})`].filter(Boolean).join(', ');
const ESPERA = 3000;

export default function UmaViagem() {
  const { nome } = useLocalSearchParams<{ nome: string }>();
  const [viagem, setViagem] = useState<Inteira>();
  const [erro, setErro] = useState('');
  const [qual, setQual] = useState(false); // um MDF-e por estado: pergunta em qual descarregou
  const vez = useVez();
  useEffect(() => void lerProntidao().catch(() => undefined), []); // quem entra direto aqui, e só dirige, vê o menu dele
  const lista = useSoDirige() ? '/inicio' : '/viagens';
  const ler = () => chamar(`rota.emissor.viagens.ler?nota=${encodeURIComponent(nome)}`).then((v) => (setViagem(v), setErro('')), (e) => setErro(porque(e)));
  useEffect(() => void ler(), [nome, vez]);
  const esperando = viagem?.situacao === 'Emitindo';
  useEffect(() => {
    if (!esperando) return;
    const relogio = setInterval(ler, ESPERA);
    return () => clearInterval(relogio);
  }, [esperando, nome]);

  const prontos = viagem?.documentos.filter((d) => d.situacao === 'Autorizado') ?? [];
  const varios = (d: Documento) => prontos.filter((x) => x.tipo === d.tipo).length > 1;
  const url = (d: Documento) => urlDaViagem(nome, d.tipo, d.chave);
  const aGuardar = pdfsDaViagem(nome, prontos).join(' ');
  // Antes de perder o sinal: os PDFs ficam no aparelho sem ninguém pedir.
  useEffect(() => void (aGuardar && guardarViagem(aGuardar.split(' ')).catch(() => undefined)), [aGuardar]);

  const alto = <><Voltar href={lista} texto="Viagens" /><Titulo>Viagem</Titulo></>;
  if (!viagem && erro) return <Tela estreita>{alto}<Aviso texto={erro} /></Tela>;
  if (!viagem)
    return (
      <TelaCarregando estreita oque="Abrindo a viagem" topo={alto}>
        <OssoSelo />
        <OssoPlaca><OssoTrajeto botao={96} /><Osso l="88%" a={52} /></OssoPlaca>
        <OssoPlaca><Osso l="80%" a={52} /><OssoDados n={2} /></OssoPlaca>
      </TelaCarregando>
    );

  const abertos = prontos.filter((d) => d.tipo === 'MDF-e');
  const encerrar = async (chave?: string) => {
    setErro('');
    setQual(false);
    try {
      setViagem(await chamar('rota.emissor.viagens.encerrar', { nota: nome, ...(chave ? { chave } : {}) }, await assinatura('Encerrar', nome)));
    } catch (e) {
      setErro(porque(e));
    }
  };
  const [de, para] = pontas(viagem);
  return (
    <Chegou><Tela estreita>
      {alto}
      <SeloDaNota situacao={viagem.situacao} evento={viagem.encerrando ? 'Encerrar' : null} />
      <Aviso texto={erro} />
      <Aviso tom="aviso" titulo="O MDF-e ainda está aberto" texto={viagem.aviso ?? ''} />
      <Placa titulo={viagem.encerrando ? 'Encerrando' : viagem.mdfe_aberto && !esperando ? 'Já descarregou?' : 'Trajeto'}>
        <Trajeto de={{ nome: de }} para={{ nome: para }} />
        {viagem.encerrando ? (
          <Aviso tom="info" texto="Encerrando o MDF-e na SEFAZ. Pode deixar esta tela, o pedido continua." />
        ) : esperando ? (
          <Aviso tom="info" texto="O escritório está mexendo nesta Nota. Espere um pouco: esta tela muda sozinha." />
        ) : viagem.situacao === 'Cancelada' ? (
          <Aviso tom="aviso" texto="O escritório cancelou esta Nota. Ela não vale para esta viagem." />
        ) : viagem.falta_coletar ? (
          <Aviso tom="aviso" texto={`Ainda falta a coleta em ${viagem.falta_coletar}. Para encerrar antes dela, fale com o escritório.`} />
        ) : qual ? (
          <View style={{ gap: 10 }}>
            <Texto>Esta viagem tem um MDF-e por estado de descarga. Em qual estado você descarregou?</Texto>
            {abertos.map((d) => <Botao key={d.chave} e={botoes} secundario texto={`Descarreguei em ${d.para}`} acao={() => encerrar(d.chave)} />)}
            <Botao e={botoes} secundario texto="Voltar" acao={() => setQual(false)} />
          </View>
        ) : abertos.length ? (
          <>
            <Segurar texto="Descarreguei" ajuda="Segure por 1 segundo para encerrar" acao={() => (abertos.length > 1 ? setQual(true) : encerrar())} />
            <Texto apoio>Isso encerra o MDF-e e avisa o escritório. O app não tem como desfazer.</Texto>
          </>
        ) : viagem.situacao === 'Encerrada' ? (
          <Aviso tom="ok" texto="MDF-e encerrado. O escritório já sabe." />
        ) : viagem.documentos.some((d) => d.tipo === 'CT-e') ? (
          <Aviso tom="aviso" texto={viagem.mdfe_da_transportadora ? 'O MDF-e desta viagem é o da transportadora. Peça o PDF ao escritório, para a fiscalização.' : 'Falta MDF-e nesta viagem. Confira com o escritório antes de seguir.'} />
        ) : null}
      </Placa>
      {prontos.length ? (
        <Placa titulo="Para a fiscalização">
          <Texto apoio>Os PDFs ficam neste aparelho e abrem sem sinal.</Texto>
          {prontos.map((d) => (
            <Botao
              key={d.chave} e={botoes} secundario icone="file-check" texto={`Abrir o ${PDF[d.tipo]}${varios(d) ? ` ${d.tipo === 'MDF-e' && d.para ? `de ${d.para}` : d.numero}` : ''}`}
              acao={() => compartilhar(url(d), `${PDF[d.tipo]}-${nome}${varios(d) ? `-${d.numero}` : ''}.pdf`, 'application/pdf').then(() => setErro(''), (e) => setErro(porque(e)))}
            />
          ))}
        </Placa>
      ) : null}
      {viagem.entregas.map((x, i) => (
        <Placa key={i} titulo={viagem.entregas.length > 1 ? `Entrega ${i + 1}` : 'Coleta e entrega'}>
          <Dados
            linhas={[
              ['Coleta', x.coleta.nome ?? ''], ['Onde coleta', onde(x.coleta)], ['Entrega', x.entrega.nome ?? ''], ['Onde entrega', onde(x.entrega)],
              ...(x.peso ? [['Peso', br.peso(x.peso)] as [string, string]] : []),
            ]}
          />
        </Placa>
      ))}
      <Placa titulo="Dados da viagem">
        <Dados linhas={[['Empresa', viagem.empresa], ['Placas', viagem.placas.join(', ')], ...(viagem.produto ? [['Carga', viagem.produto] as [string, string]] : [])]} />
      </Placa>
    </Tela></Chegou>
  );
}
