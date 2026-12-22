import {build} from 'esbuild';
import {delimiter} from 'node:path';
const options = {nodePaths:process.env.NODE_PATH?.split(delimiter).filter(Boolean) ?? [],bundle:true,minify:true,platform:'browser',target:'es2022',legalComments:'linked'};
await build({...options,entryPoints:['src/worker.js'],outfile:'dist/analysis-worker.js',format:'esm'});
await build({...options,entryPoints:['src/paired.js'],outfile:'dist/evidence-bundle.js',format:'iife'});
