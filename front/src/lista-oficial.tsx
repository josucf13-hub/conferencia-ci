// Banco e NCM: a pessoa procura pelo nome e escolhe, em vez de saber o número. As listas são as oficiais
// (rota/nucleo/listas.py). Quem sabe o número continua digitando, também sem internet.
import { useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { chaveDe, Escolhido, type Tocavel } from './cidade';
import { Campo, estilos } from './componentes';
import { Achado } from './pecas';

type Item = { codigo: string; nome: string };
type Props = { rotulo: string; valor?: string | null; mudar: (codigo: string) => void; erro?: string; e?: Parameters<typeof Campo>[0]['e'] };

function CampoDaLista({ rotulo, valor, mudar, erro, e, numero, buscar, vazio, sugerir = '' }: Props & { numero: RegExp; buscar: (texto: string) => Promise<Item[]>; vazio: string; sugerir?: string }) {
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
    return <Escolhido e={e} rotulo={rotulo} texto={[valor, nome].filter(Boolean).join(' ')} caixa={pronta} trocar={() => setTexto('')} />;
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
          codigo={x.codigo}
          texto={x.nome}
          acao={() => {
            clearTimeout(espera.current);
            focar.current = true;
            setTexto(undefined);
            mudar(x.codigo);
          }}
        />
      ))}</View> : null}
      {falta ? <Text role="alert" style={estilos.erro}>{falta}</Text> : procura && achados?.length === 0 ? <Text style={estilos.ajuda}>{vazio}</Text> : null}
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
