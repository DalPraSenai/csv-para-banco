# csv-para-banco

Ferramenta simples para transformar arquivos CSV exportados do Excel em um banco SQLite.

Por padrao, cada arquivo `.csv` vira uma tabela com o mesmo nome do arquivo, incluindo a extensao. Exemplo: `clientes.csv` vira a tabela `"clientes.csv"`.

## O que preserva

- Nome original do arquivo CSV.
- Nome da tabela igual ao nome do arquivo por padrao.
- Cabecalhos como nomes das colunas, quando possivel.
- Todos os valores como texto, para evitar conversao errada de telefone, CPF, CEP, codigo, data ou valor monetario.
- Ordem de importacao das linhas.
- Metadados da importacao em `_csv_imports` e `_csv_columns`.

Se um CSV tiver cabecalho repetido ou vazio, o SQLite exige nomes unicos. Nesses casos, a ferramenta cria um nome de coluna valido, mas guarda o cabecalho original em `_csv_columns`.

## Instalar

Se o Windows nao reconhecer `python`, instale primeiro:

```powershell
winget install Python.Python.3.12
```

Depois abra um PowerShell novo e rode:

```powershell
cd C:\Users\PCNEW\Documents\GitHub\csv-para-banco
python -m pip install -e .
```

## Usar

Importar todos os CSVs de uma pasta:

```powershell
csv-para-banco .\examples -o .\saida\banco.sqlite
```

Importar arquivos especificos:

```powershell
csv-para-banco .\clientes.csv .\produtos.csv -o .\banco.sqlite
```

Importar subpastas tambem:

```powershell
csv-para-banco .\planilhas -o .\banco.sqlite --recursive
```

Usar nome da tabela sem `.csv`:

```powershell
csv-para-banco .\planilhas -o .\banco.sqlite --table-name-mode stem
```

## Conferir pelo Python

```powershell
python -c "import sqlite3; c=sqlite3.connect(r'.\saida\banco.sqlite'); print(c.execute('select name from sqlite_master where type=''table''').fetchall())"
```

Consulta de exemplo:

```sql
SELECT * FROM "clientes.csv";
SELECT * FROM "_csv_imports";
```

## Opcoes principais

```text
csv-para-banco INPUT [INPUT ...] -o banco.sqlite

INPUT pode ser arquivo CSV ou pasta.

--recursive              procura CSVs tambem nas subpastas
--if-exists replace      recria tabelas existentes, padrao
--if-exists append       adiciona linhas se a estrutura for igual
--if-exists fail         falha se a tabela ja existir
--encoding auto          detecta utf-8-sig, utf-8, cp1252 ou latin-1
--delimiter auto         detecta , ; tab ou |
--table-name-mode file   tabela usa nome completo do arquivo, padrao
--table-name-mode stem   tabela usa nome sem extensao
```

## Desenvolvimento

Rodar testes:

```powershell
python -m unittest discover -s tests
```
