import { existsSync, renameSync, rmSync } from "node:fs";

const at = (name) => new URL(`../${name}`, import.meta.url);
rmSync(at("dist.old"), { recursive: true, force: true });
if (existsSync(at("dist"))) renameSync(at("dist"), at("dist.old"));
renameSync(at("dist.new"), at("dist"));
rmSync(at("dist.old"), { recursive: true, force: true });
