import numpy as np



def build_vertex_neighbours(connected_vert_pairs, num_vertices):
    # Make undirected arcs
    a = connected_vert_pairs[:, 0].astype(np.int32, copy=False)
    b = connected_vert_pairs[:, 1].astype(np.int32, copy=False)
    origins    = np.concatenate([a, b], axis=0)
    neighbours = np.concatenate([b, a], axis=0)

    # Sort arcs by source to get CSR slices
    order = np.argsort(origins, kind='stable')
    origins    = origins[order]
    neighbours = neighbours[order]

    # Degrees and offsets
    degrees = np.bincount(origins, minlength=num_vertices).astype(np.int32, copy=False)
    offsets = np.zeros(num_vertices + 1, dtype=np.int32)
    np.cumsum(degrees, out=offsets[1:])
    
    return neighbours, offsets, degrees


        
def get_neighbours(vert_id: int, nbrs, offsets) -> np.ndarray:
    i0, i1 = offsets[vert_id], offsets[vert_id+1]
    return nbrs[i0:i1]



def build_anchor_adjacency(anchored_vert_mask, neighbours, offsets):
    anchored_vert_ids = np.flatnonzero(anchored_vert_mask)
    anchor_vid_adjacency = {vid: set() for vid in anchored_vert_ids}
    
    # For each anchor, traverse crease network to find connected anchors
    for start_anchor_vid in anchored_vert_ids:
        visited = set([start_anchor_vid])
        queue = [start_anchor_vid]
        
        while queue:
            current_vid = queue.pop(0)
            neighbour_vids = get_neighbours(current_vid, neighbours, offsets)
            
            for neighbour_vid in neighbour_vids:
                if neighbour_vid in visited:
                    continue
                visited.add(neighbour_vid)
                # Vids are vert ids which index the vert mask
                if anchored_vert_mask[neighbour_vid]:
                    # Found connected anchor
                    anchor_vid_adjacency[start_anchor_vid].add(neighbour_vid)
                else:
                    # Continue traversing through non-anchor vertex
                    queue.append(neighbour_vid)
    
    return anchor_vid_adjacency