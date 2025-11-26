--[[
    PL-Categorize VLC Extension v1.0
    
    Lanza la herramienta PL-Categorize desde VLC para categorizar
    la playlist actual usando la base de datos de iptv-org.
    
    Características:
    - Exporta playlist actual a archivo temporal
    - Lanza PL-Categorize con la playlist
    - Permite recargar playlist categorizada
    
    Autor: JuanTomoo
    Licencia: MIT
    Repositorio: https://github.com/juantomoo/PL-Categorize
    
    Requisitos:
    - Python 3.10+
    - PL-Categorize instalado (pip install rich rapidfuzz)
    
    Instalación:
    Linux:   ~/.local/share/vlc/lua/extensions/
    macOS:   ~/Library/Application Support/org.videolan.vlc/lua/extensions/
    Windows: %APPDATA%\vlc\lua\extensions\
    
    Uso: VLC → Ver → PL-Categorize → Categorizar Playlist
--]]

function descriptor()
    return {
        title = "PL-Categorize",
        version = "1.0",
        author = "JuanTomoo",
        url = "https://github.com/juantomoo/PL-Categorize",
        shortdesc = "Categorizador de Playlist IPTV",
        description = "Categoriza canales IPTV usando la base de datos de iptv-org. "..
                      "Requiere Python y PL-Categorize instalados.",
        capabilities = {"menu"}
    }
end

-- Variables globales
local dlg = nil
local w_status = nil
local w_script_path = nil
local exported_file = nil
local categorized_file = nil

-- Ruta por defecto del script (ajustar según instalación)
local default_script = os.getenv("HOME") .. "/Datos/Datos Juan/ProyectosSoftware/Plugins VLC/PL-Categorize/pl_categorize.py"

function activate()
    create_main_dialog()
end

function deactivate()
    if dlg then dlg:delete() end
    dlg = nil
end

function close()
    vlc.deactivate()
end

function menu()
    return {"Categorizar Playlist", "Cargar Playlist Categorizada", "Configuración", "Acerca de"}
end

function trigger_menu(id)
    if id == 1 then
        create_main_dialog()
    elseif id == 2 then
        load_categorized()
    elseif id == 3 then
        show_config()
    elseif id == 4 then
        show_about()
    end
end

function create_main_dialog()
    if dlg then dlg:delete() end
    
    dlg = vlc.dialog("PL-Categorize v1.0")
    
    -- Título
    dlg:add_label("<center><h2>🎬 PL-Categorize</h2></center>", 1, 1, 4, 1)
    dlg:add_label("<center>Categorizador de Playlist IPTV</center>", 1, 2, 4, 1)
    
    -- Info de playlist
    local playlist = vlc.playlist.get("playlist", false)
    local count = 0
    if playlist and playlist.children then
        count = #playlist.children
    end
    
    dlg:add_label("", 1, 3, 4, 1)
    dlg:add_label("<center>Canales en playlist: <b>" .. count .. "</b></center>", 1, 4, 4, 1)
    
    -- Opciones de categorización
    dlg:add_label("<b>Formato de salida:</b>", 1, 5, 4, 1)
    
    local w_format = dlg:add_dropdown(1, 6, 4, 1)
    w_format:add_value("index - Playlist índice con todos los canales", 1)
    w_format:add_value("categorized - Una playlist por categoría", 2)
    w_format:add_value("folders - Archivos organizados en carpetas", 3)
    
    -- Estado
    dlg:add_label("", 1, 7, 4, 1)
    w_status = dlg:add_label("<center>Listo para categorizar</center>", 1, 8, 4, 1)
    
    -- Botones
    dlg:add_button("▶ Categorizar", function() start_categorization(w_format:get_value()) end, 1, 9, 2, 1)
    dlg:add_button("Cerrar", close, 3, 9, 2, 1)
    
    dlg:show()
end

function start_categorization(format_id)
    -- Verificar Python
    local handle = io.popen("python3 --version 2>&1")
    local result = handle:read("*a")
    handle:close()
    
    if not result or not result:match("Python 3") then
        w_status:set_text("<center><span style='color:red'>Error: Python 3 no encontrado</span></center>")
        return
    end
    
    -- Obtener playlist
    local playlist = vlc.playlist.get("playlist", false)
    if not playlist or not playlist.children or #playlist.children == 0 then
        w_status:set_text("<center><span style='color:orange'>La playlist está vacía</span></center>")
        return
    end
    
    w_status:set_text("<center>Exportando playlist...</center>")
    vlc.misc.mwait(vlc.misc.mdate() + 100000)
    
    -- Exportar playlist a archivo temporal
    local user_dir = vlc.config.userdatadir()
    exported_file = user_dir .. "/vlc_export_" .. os.date("%Y%m%d_%H%M%S") .. ".m3u8"
    categorized_file = exported_file:gsub("%.m3u8$", "_categorized.m3u8")
    
    local f = io.open(exported_file, "w")
    if not f then
        w_status:set_text("<center><span style='color:red'>Error: No se puede escribir archivo</span></center>")
        return
    end
    
    f:write("#EXTM3U\n")
    for _, item in pairs(playlist.children) do
        if item.path then
            local name = item.name or "Unknown"
            -- Intentar extraer grupo del nombre si existe
            local group = ""
            if item.meta and item.meta["group"] then
                group = ' group-title="' .. item.meta["group"] .. '"'
            end
            f:write(string.format('#EXTINF:-1%s,%s\n', group, name))
            f:write(item.path .. "\n")
        end
    end
    f:close()
    
    vlc.msg.info("[PL-Categorize] Playlist exportada a: " .. exported_file)
    
    -- Determinar formato
    local format_arg = "index"
    if format_id == 2 then
        format_arg = "categorized"
    elseif format_id == 3 then
        format_arg = "folders"
    end
    
    -- Construir comando
    local script_path = default_script
    
    -- Verificar si existe el script
    local check = io.open(script_path, "r")
    if not check then
        -- Intentar buscar en PATH
        script_path = "pl_categorize.py"
    else
        check:close()
    end
    
    w_status:set_text("<center>Lanzando PL-Categorize...</center>")
    vlc.misc.mwait(vlc.misc.mdate() + 100000)
    
    -- Lanzar en terminal externa para ver el progreso
    local cmd = string.format(
        [[gnome-terminal --title="PL-Categorize" -- bash -c 'python3 "%s" "%s" --format %s --output "%s"; echo ""; echo "Presiona Enter para cerrar..."; read' &]],
        script_path, exported_file, format_arg, categorized_file
    )
    
    -- Alternativa para otros entornos
    local terminal = os.getenv("TERMINAL") or "gnome-terminal"
    if terminal:match("konsole") then
        cmd = string.format(
            [[konsole --title "PL-Categorize" -e bash -c 'python3 "%s" "%s" --format %s --output "%s"; echo ""; echo "Presiona Enter para cerrar..."; read' &]],
            script_path, exported_file, format_arg, categorized_file
        )
    elseif terminal:match("xterm") then
        cmd = string.format(
            [[xterm -title "PL-Categorize" -e 'python3 "%s" "%s" --format %s --output "%s"; echo ""; echo "Presiona Enter para cerrar..."; read' &]],
            script_path, exported_file, format_arg, categorized_file
        )
    end
    
    vlc.msg.info("[PL-Categorize] Ejecutando: " .. cmd)
    os.execute(cmd)
    
    w_status:set_text([[<center>
<span style='color:green'><b>PL-Categorize iniciado</b></span><br/>
Mira la ventana de terminal para el progreso.<br/>
Usa "Cargar Playlist Categorizada" cuando termine.
</center>]])
    
end

function load_categorized()
    if not categorized_file then
        -- Buscar último archivo categorizado
        local user_dir = vlc.config.userdatadir()
        local handle = io.popen("ls -t '" .. user_dir .. "'/*_categorized.m3u8 2>/dev/null | head -1")
        categorized_file = handle:read("*l")
        handle:close()
    end
    
    if not categorized_file or categorized_file == "" then
        local d = vlc.dialog("PL-Categorize")
        d:add_label("No se encontró playlist categorizada.\nEjecuta 'Categorizar' primero.", 1, 1, 1, 1)
        d:add_button("OK", function() d:delete() end, 1, 2, 1, 1)
        d:show()
        return
    end
    
    -- Verificar que existe
    local f = io.open(categorized_file, "r")
    if not f then
        local d = vlc.dialog("PL-Categorize")
        d:add_label("Archivo no encontrado:\n" .. categorized_file, 1, 1, 1, 1)
        d:add_button("OK", function() d:delete() end, 1, 2, 1, 1)
        d:show()
        return
    end
    f:close()
    
    -- Cargar en VLC
    vlc.playlist.clear()
    vlc.playlist.add({{path = categorized_file}})
    
    local d = vlc.dialog("PL-Categorize")
    d:add_label("<center><b>Playlist categorizada cargada</b></center>", 1, 1, 1, 1)
    d:add_label(categorized_file, 1, 2, 1, 1)
    d:add_button("OK", function() d:delete() end, 1, 3, 1, 1)
    d:show()
    
    vlc.msg.info("[PL-Categorize] Playlist cargada: " .. categorized_file)
end

function show_config()
    local d = vlc.dialog("PL-Categorize - Configuración")
    
    d:add_label("<b>Ruta del script pl_categorize.py:</b>", 1, 1, 2, 1)
    w_script_path = d:add_text_input(default_script, 1, 2, 2, 1)
    
    d:add_label("\nSi PL-Categorize está instalado globalmente,\npuedes dejarlo como 'pl_categorize.py'", 1, 3, 2, 1)
    
    d:add_button("Guardar", function()
        default_script = w_script_path:get_text()
        d:delete()
    end, 1, 4, 1, 1)
    d:add_button("Cancelar", function() d:delete() end, 2, 4, 1, 1)
    
    d:show()
end

function show_about()
    local d = vlc.dialog("Acerca de PL-Categorize")
    d:add_label("<center><h2>🎬 PL-Categorize v1.0</h2></center>", 1, 1, 1, 1)
    d:add_label([[
<center>
Integración VLC para PL-Categorize

<b>Características:</b>
• Categoriza canales con base de datos de 38,000+ canales
• Enriquece metadatos (país, idioma, categoría)
• Múltiples formatos de salida
• Interfaz CLI con progreso visual

<b>Requisitos:</b>
• Python 3.10+
• rich, rapidfuzz (pip install rich rapidfuzz)

<b>Autor:</b> JuanTomoo
<b>Licencia:</b> MIT

<b>Repositorio:</b>
github.com/juantomoo/PL-Categorize

<i>"Being able to use imagination and thought in connection
with experiencing and producing works of one's own choice."</i>
— Martha C. Nussbaum
</center>
]], 1, 2, 1, 1)
    d:add_button("Cerrar", function() d:delete() end, 1, 3, 1, 1)
    d:show()
end
