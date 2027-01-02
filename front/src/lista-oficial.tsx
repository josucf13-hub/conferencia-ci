// Banco, NCM e seguradora: a pessoa procura pelo nome e escolhe, em vez de saber o número. Banco e NCM são listas oficiais; a
// de seguradoras é mantida no Desk (rota/nucleo/listas.py). Quem sabe o número continua digitando, também sem internet.
import { useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { chaveDe, Escolhido, type Tocavel } from './cidade';
import { Campo, estilos } from './componentes';
import { documento } from './formatos';
import { Achado } from './pecas';
import { nomeDoCnpj, soDocumento } from './preencher';

type Item = { codigo: string; nome: string; rotulo?: string; sub?: string }; // rotulo: o que aparece no lugar do código
type Props = { rotulo: string; valor?: string | null; mudar: (codigo: string) => void; erro?: string; e?: Parameters<typeof Campo>[0]['e'] };

function CampoDaLista({ rotulo, valor, mudar, erro, e, numero, buscar, vazio, sugerir = '', escolhido }: Props & { numero: RegExp; buscar: (texto: string) => Promise<Item[]>; vazio: string; sugerir?: string; escolhido?: string }) {
  const [texto, setTexto] = useState<string>(); // o que está sendo digitado; sem ele, vale o guardado
  const [achados, setAchados] = useState<Item[]>(); // sem resposta ainda, ou sem internet
  const [saiu, setSaiu] = useState(false);
  const espera = useRef<ReturnType<typeof setTimeout>>(undefined);
  const focar = useRef(false);
  const procura = texto || valor || sugerir;

  useEffect(() => {
    let vale = true;
    const busca = setTimeout(() => {
      // Sem internet não há lista: o número digitado vale, e o servidor confere ao salvar.
      if (procura) buscar(procura).then((x) => vale && setAchados(x), () => vale && setAchados(undefined));
      else setAchados(undefined);
    }, texto ? 300 : 0);
    return () => { vale = false; clearTimeout(busca); };
  }, [procura, texto, buscar]);
  useEffect(() => () => clearTimeout(espera.current), []);

  if (texto === undefined && valor && numero.test(valor) && !erro) {
    const nome = achados?.find((x) => x.codigo === valor)?.nome;
    const pronta = (x: Tocavel | null) => {
      if (x && focar.current) x.focus?.(); // o campo sumiu com o toque: o foco vai para a resposta
      focar.current = false;
    };
    return <Escolhido e={e} rotulo={rotulo} texto={escolhido ?? [valor, nome].filter(Boolean).join(' ')} caixa={pronta} trocar={() => setTexto('')} />;
  }
  const falta = saiu && texto && !valor ? vazio : erro;
  return (
    <View>
      <Campo
        e={e}
        rotulo={rotulo}
        valor={texto ?? valor}
        mudar={(v) => {
          const so = v.replace(/[.\s]/g, '');
          setTexto(v);
          setSaiu(false);
          mudar(numero.test(so) ? so : '');
        }}
        autoFocus={texto === ''}
        autoCorrect={false}
        {...(falta ? { 'aria-invalid': true } : null)}
        onBlur={() => {
          // O toque na lista também tira o foco do campo: espera por ele antes de mexer na tela.
          clearTimeout(espera.current);
          espera.current = setTimeout(() => (setSaiu(true), setTexto((t) => (t && !valor ? t : undefined))), 150);
        }}
      />
      {achados?.length ? <View style={estilos.achados}>{achados.map((x) => (
        <Achado
          key={x.codigo}
          icone="search"
          codigo={x.rotulo ?? x.codigo}
          texto={x.nome}
          sub={x.sub}
          acao={() => {
            clearTimeout(espera.current);
            focar.current = true;
            setTexto(undefined);
            mudar(x.codigo);
          }}
        />
      ))}</View> : null}
      {falta ? <Text role="alert" style={estilos.erro}>{falta}</Text> : procura && achados?.length === 0 ? <Text style={estilos.ajuda}>{texto || valor ? vazio : vazio.replace('Não achamos. ', '')}</Text> : null}
    </View>
  );
}

let bancos: Promise<Item[]> | undefined;
export const esquecerBancos = () => { bancos = undefined; };
async function buscarBanco(texto: string) {
  bancos ??= chamar('rota.nucleo.listas.bancos').then((x: [string, string][]) => x.map(([codigo, nome]) => ({ codigo, nome })));
  bancos.catch(esquecerBancos); // sem sinal agora: tenta de novo na próxima letra
  const palavras = chaveDe(texto).split(' ');
  return (await bancos).filter((b) => palavras.every((p) => `${b.codigo} ${chaveDe(b.nome)}`.includes(p))).slice(0, 6);
}
export const CampoBanco = (props: Props) => <CampoDaLista {...props} numero={/^\d{3}$/} buscar={buscarBanco} vazio="Não achamos. Digite o nome do banco ou os 3 números." />;

const buscarNcm = async (texto: string): Promise<Item[]> =>
  (await chamar(`rota.nucleo.listas.buscar_ncm?texto=${encodeURIComponent(texto)}`)).map((x: { codigo: string; descricao: string }) => ({ codigo: x.codigo, nome: x.descricao }));
/** `produto`: o nome da carga na DANFE. Com o NCM vazio, oferece os códigos dele. */
export const CampoNcm = ({ produto, ...props }: Props & { produto?: string | null }) => (
  <CampoDaLista {...props} numero={/^\d{8}$/} buscar={buscarNcm} vazio="Não achamos. Digite o nome da carga ou os 8 números." sugerir={produto?.slice(0, 80)} />
);

type Seguradora = { cnpj: string; nome: string; razao_social: string; nomes_antigos?: string | null };
type DoSeguro = { seguradora?: string | null; seguradora_cnpj?: string | null };
let seguradoras: Promise<Seguradora[]> | undefined; // uma leitura por abertura do app
export const esquecerSeguradoras = () => { seguradoras = undefined; };
const lerSeguradoras = () => {
  seguradoras ??= chamar('rota.nucleo.listas.seguradoras');
  seguradoras.catch(esquecerSeguradoras);
  return seguradoras;
};
const buscarSeguradora = async (texto: string): Promise<Item[]> => {
  const numero = texto.replace(/\D/g, '');
  const palavras = chaveDe(texto).split(' ').filter((p) => !/^segur/.test(p)); // "Tokio Marine Seguros" é a Tokio Marine Seguradora
  return (await lerSeguradoras())
    .filter((s) => (numero.length > 3 ? s.cnpj.startsWith(numero) : palavras.every((p) => chaveDe(`${s.nome} ${s.razao_social} ${s.nomes_antigos ?? ''}`).includes(p))))
    .slice(0, 6)
    .map((s) => ({ codigo: s.cnpj, rotulo: s.nome, nome: s.razao_social, sub: [`CNPJ ${documento(s.cnpj)}`, s.nomes_antigos && `antes ${s.nomes_antigos}`].filter(Boolean).join(', ') }));
};
/** O nome que cabe no seguro do MDF-e (xSeg, até 30 letras), cortado no fim de uma palavra. */
const nomeNoSeguro = (nome: string) =>
  nome.length <= 30 ? nome : nome.slice(0, 31).replace(/\s+\S*$/, '').replace(/\s+(d[aeo]s?|e)$/i, '').slice(0, 30);

/** Escolhida pelo nome, a seguradora traz o CNPJ e a razão social. Quem não acha a sua, ou está sem internet, digita os dois. */
export function CampoSeguradora({ valor, mudar, erros = {}, e }: {
  valor: DoSeguro; mudar: (novo: (atual: DoSeguro) => { seguradora?: string; seguradora_cnpj?: string }) => void; erros?: Record<string, string | undefined>; e?: Props['e'];
}) {
  const [digita, setDigita] = useState(false);
  const [semLista, setSemLista] = useState(false);
  useEffect(() => {
    let vale = true;
    lerSeguradoras().catch(() => vale && setSemLista(true));
    return () => { vale = false; };
  }, []);
  const cnpj = soDocumento(valor.seguradora_cnpj);
  const nome = valor.seguradora ?? '';
  const digitou = (v: string) => {
    setDigita(true);
    mudar(() => ({ seguradora_cnpj: v }));
    // O CNPJ traz o nome, se a pessoa ainda não escreveu.
    nomeDoCnpj(v).then((achou) => achou && mudar((atual) => (atual.seguradora ? {} : { seguradora: nomeNoSeguro(achou) })));
  };
  if (digita || (cnpj ? !nome : nome || semLista)) {
    return (
      <>
        <Campo e={e} rotulo="CNPJ da seguradora" formato="cnpj" valor={valor.seguradora_cnpj ?? ''} mudar={digitou} erro={erros.seguradora_cnpj} />
        <Campo e={e} rotulo="Seguradora" valor={nome} mudar={(v) => (setDigita(true), mudar(() => ({ seguradora: v })))} erro={erros.seguradora} />
        {semLista ? null : <Achado icone="search" texto="Escolher a seguradora pelo nome" acao={() => (setDigita(false), mudar(() => ({ seguradora: '', seguradora_cnpj: '' })))} />}
      </>
    );
  }
  return (
    <>
      <CampoDaLista
        e={e}
        rotulo="Seguradora"
        valor={cnpj}
        escolhido={`${nome}, CNPJ ${documento(cnpj)}`}
        numero={/^[0-9A-Z]{12}\d{2}$/}
        buscar={buscarSeguradora}
        erro={erros.seguradora_cnpj || erros.seguradora}
        vazio="Não achamos. Confira o nome ou toque em Não achei a minha."
        mudar={(codigo) => {
          if (!codigo) return mudar(() => ({ seguradora: '', seguradora_cnpj: '' }));
          lerSeguradoras().then((todas) => {
            const s = todas.find((x) => x.cnpj === codigo);
            if (s) mudar(() => ({ seguradora: nomeNoSeguro(s.razao_social), seguradora_cnpj: codigo }));
            else digitou(codigo);
          }, () => digitou(codigo));
        }}
      />
      {cnpj ? null : <Achado icone="search" texto="Não achei a minha" sub="Digitar o CNPJ da seguradora" acao={() => setDigita(true)} />}
    </>
  );
}
