//import * as THREE from "./libs/three/build/three.module.js"; 
import { GLTFLoader } from "./libs/three/examples/jsm/loaders/GLTFLoader.js";

export function initLoader(scene){
    
    const input = document.getElementById("model-upload"); 
// file input button in HTML
    input.addEventListener("change", function(event) {
        const file = event.target.files[0]; 
        if (!file) return; //maybe put error message?
        console.log("File picked:", file.name); //error message

        const reader = new FileReader(); 
        reader.readAsArrayBuffer(file); //for GLB & Obj 

        reader.onload = function (){
            console.log("File read successfully:"); 
            const loader = new GLTFLoader(); 
            loader.parse(reader.result, "", function (gltf){
                console.log("Model loaded:", gltf); //input log
                scene.add(gltf.scene); 

            }, function (error) {
                console.error("Load failed:", error);// log fail
            });
         };
    }); 
}